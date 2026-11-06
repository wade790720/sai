mod config;
mod runtime;

use config::LaunchConfig;
use runtime::Notice;
use std::{
    env,
    path::PathBuf,
    sync::{mpsc::Sender, Mutex},
};
use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

enum Phase {
    Loading,
    Runtime,
    Failed(String),
    Closing,
    CleanupFailed(String),
    Closed,
}

struct Desktop {
    phase: Mutex<Phase>,
    stop: Mutex<Option<Sender<()>>>,
    config_path: PathBuf,
}

fn local_page(url: &tauri::Url) -> bool {
    ((url.scheme() == "http" && url.host_str() == Some("tauri.localhost"))
        || (url.scheme() == "tauri" && url.host_str() == Some("localhost")))
        && matches!(url.path(), "/" | "/index.html")
        && url.port().is_none()
        && url.query().is_none()
}

fn render_error(window: &WebviewWindow, desktop: &Desktop) {
    let phase = desktop.phase.lock().unwrap();
    let message = match &*phase {
        Phase::Failed(message) | Phase::CleanupFailed(message) => message,
        _ => return,
    };
    let message = serde_json::to_string(message).unwrap();
    let detail =
        serde_json::to_string(&format!("設定檔：{}", desktop.config_path.display())).unwrap();
    let _ = window.eval(&format!(
        "if (document.getElementById('message')) {{ document.getElementById('title').textContent = '無法開啟 Sai'; document.getElementById('message').textContent = {message}; document.getElementById('detail').textContent = {detail}; }}"
    ));
}

fn apply(app: &tauri::AppHandle, notice: Notice) {
    let desktop = app.state::<Desktop>();
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let mut phase = desktop.phase.lock().unwrap();
    match notice {
        Notice::Stopped => {
            *phase = Phase::Closed;
            drop(phase);
            app.exit(0);
        }
        Notice::Ready(origin)
            if !matches!(
                *phase,
                Phase::Closing | Phase::CleanupFailed(_) | Phase::Closed
            ) =>
        {
            *phase = Phase::Runtime;
            drop(phase);
            if window.navigate(origin.parse().unwrap()).is_err() {
                apply(
                    app,
                    Notice::Failed("無法顯示 Sai 介面。請關閉視窗後重新開啟。".into()),
                );
            }
        }
        Notice::Failed(message)
            if !matches!(
                *phase,
                Phase::Closing | Phase::CleanupFailed(_) | Phase::Closed
            ) =>
        {
            *phase = Phase::Failed(message);
            drop(phase);
            show_error(&window, &desktop);
        }
        Notice::CleanupFailed(message) => {
            *phase = Phase::CleanupFailed(message);
            drop(phase);
            show_error(&window, &desktop);
        }
        _ => {}
    }
}

fn show_error(window: &WebviewWindow, desktop: &Desktop) {
    if window.url().is_ok_and(|url| local_page(&url)) {
        render_error(window, desktop);
    } else {
        let _ = window.navigate("http://tauri.localhost/index.html".parse().unwrap());
    }
}

fn request_close(app: &tauri::AppHandle) -> bool {
    let desktop = app.state::<Desktop>();
    let mut phase = desktop.phase.lock().unwrap();
    if matches!(*phase, Phase::Closed) {
        return false;
    }
    *phase = Phase::Closing;
    if let Some(stop) = desktop.stop.lock().unwrap().as_ref() {
        let _ = stop.send(());
    }
    true
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .setup(|app| {
            let resources = app.path().resource_dir()?;
            let config_path = env::var_os("SAI_DESKTOP_CONFIG")
                .map(PathBuf::from)
                .unwrap_or_else(|| resources.join("launch.json"));
            let config = LaunchConfig::load(&config_path, &resources);
            let origin = config.as_ref().ok().map(|config| {
                config
                    .origin()
                    .parse::<tauri::Url>()
                    .unwrap()
                    .origin()
                    .ascii_serialization()
            });
            app.manage(Desktop {
                phase: Mutex::new(Phase::Loading),
                stop: Mutex::new(None),
                config_path,
            });
            let window =
                WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                    .title("Sai")
                    .inner_size(1200.0, 800.0)
                    .min_inner_size(760.0, 560.0)
                    .on_navigation(move |url| {
                        local_page(url)
                            || origin.as_ref().is_some_and(|origin| {
                                url.origin().ascii_serialization() == *origin
                                    && url.username().is_empty()
                                    && url.password().is_none()
                            })
                    })
                    .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
                    .on_page_load(|window, payload| {
                        if payload.event() == tauri::webview::PageLoadEvent::Finished
                            && local_page(payload.url())
                        {
                            let app = window.app_handle().clone();
                            let _ = window.clone().run_on_main_thread(move || {
                                render_error(&window, &app.state::<Desktop>())
                            });
                        }
                    })
                    .build()?;
            let handle = app.handle().clone();
            window.on_window_event(move |event| {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                    if request_close(&handle) {
                        api.prevent_close();
                    }
                }
            });
            let handle = app.handle().clone();
            let stop = runtime::start(config, move |notice| {
                let app = handle.clone();
                let _ = handle.run_on_main_thread(move || apply(&app, notice));
            });
            let desktop = app.state::<Desktop>();
            let phase = desktop.phase.lock().unwrap();
            *desktop.stop.lock().unwrap() = Some(stop.clone());
            if matches!(*phase, Phase::Closing) {
                let _ = stop.send(());
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Sai desktop initialization failed");
    app.run(|app, event| {
        if let RunEvent::ExitRequested { api, .. } = event {
            if request_close(app) {
                api.prevent_exit();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_page_does_not_allow_other_hosts_or_paths() {
        assert!(local_page(
            &"http://tauri.localhost/index.html".parse().unwrap()
        ));
        for url in [
            "http://tauri.localhost/other",
            "http://tauri.localhost:9000/",
            "http://example.com/index.html",
        ] {
            assert!(!local_page(&url.parse().unwrap()));
        }
    }
}
