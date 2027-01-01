use crate::config::LaunchConfig;
use reqwest::{blocking::Client, redirect::Policy};
use serde::Deserialize;
use std::{
    error::Error,
    io::{self, Read},
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver, RecvTimeoutError, Sender},
    thread,
    time::{Duration, Instant, SystemTime},
};
use uuid::Uuid;

const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const STARTUP_TIMEOUT: Duration = Duration::from_secs(60);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
const POLL: Duration = Duration::from_millis(100);
const MAX_STATUS_BYTES: u64 = 1024 * 1024;
/// sai/erase.py EXIT_ALREADY_OPEN: another Sai has this data open, and `data.runtimes/refused-by.txt` holds its port.
const EXIT_ALREADY_OPEN: i32 = 17;

pub(crate) enum Notice {
    Ready(String),
    Failed(String),
    CleanupFailed(String),
    Stopped,
}

enum Session {
    Attached,
    Owned(OwnedRuntime),
}

struct OwnedRuntime {
    child: Child,
    token: String,
    identity: Option<Identity>,
}

#[derive(Deserialize)]
struct Status {
    ok: bool,
    runtime_identity: Identity,
}

#[derive(Deserialize, PartialEq)]
struct Identity {
    pid: u32,
    started_at: String,
    port: u16,
    workspace_id: String,
    git_commit: Option<String>,
    spec_version: Option<String>,
}

enum Probe {
    Absent,
    Ready(Identity),
}

enum Startup {
    Ready,
    Cancelled,
    Failed(String),
}

pub(crate) fn start(
    config: Result<LaunchConfig, String>,
    report: impl Fn(Notice) + Send + 'static,
) -> Sender<()> {
    let (send, receive) = mpsc::channel();
    thread::spawn(move || worker(config, receive, report));
    send
}

fn stopped(stop: &Receiver<()>, timeout: Duration) -> bool {
    !matches!(stop.recv_timeout(timeout), Err(RecvTimeoutError::Timeout))
}

fn worker(config: Result<LaunchConfig, String>, stop: Receiver<()>, report: impl Fn(Notice)) {
    let config = match config {
        Ok(config) => config,
        Err(message) => {
            report(Notice::Failed(message));
            let _ = stop.recv();
            report(Notice::Stopped);
            return;
        }
    };
    if stopped(&stop, Duration::ZERO) {
        report(Notice::Stopped);
        return;
    }
    let client = Client::builder()
        .no_proxy()
        .redirect(Policy::none())
        .timeout(REQUEST_TIMEOUT)
        .build();
    let result = client
        .map_err(|_| "無法建立本機連線。請關閉 Sai 後重新開啟。".to_string())
        .and_then(|client| establish(&config, &client, &stop).map(|session| (client, session)));
    let (client, mut session) = match result {
        Ok(value) => value,
        Err(message) => {
            report(Notice::Failed(message));
            let _ = stop.recv();
            report(Notice::Stopped);
            return;
        }
    };
    let Some(mut session) = session.take() else {
        report(Notice::Stopped);
        return;
    };
    let startup = match &mut session {
        Session::Attached => Startup::Ready,
        Session::Owned(owned) => wait_ready(owned, &config, &client, &stop, STARTUP_TIMEOUT),
    };
    let cancelled = matches!(startup, Startup::Cancelled);
    match startup {
        Startup::Ready => {
            report(Notice::Ready(config.origin()));
            while !stopped(&stop, POLL) {
                if let Session::Owned(owned) = &mut session {
                    match owned.child.try_wait() {
                        Ok(None) => continue,
                        Ok(Some(status)) => report(Notice::Failed(format!("本機服務已結束（{status}）。請檢查 Python 與 Sai 相依套件，再重新開啟 Sai。"))),
                        Err(_) => report(Notice::Failed("無法讀取本機服務狀態。請關閉 Sai 後檢查 Python。".into())),
                    }
                    let _ = stop.recv();
                    break;
                }
            }
        }
        Startup::Failed(message) => {
            let close_requested = cleanup(&mut session, &config, &client, &report, &stop);
            report(Notice::Failed(message));
            if !close_requested {
                let _ = stop.recv();
            }
        }
        Startup::Cancelled => {}
    }
    if cancelled || matches!(session, Session::Owned(_)) {
        cleanup(&mut session, &config, &client, &report, &stop);
    }
    report(Notice::Stopped);
}

fn establish(
    config: &LaunchConfig,
    client: &Client,
    stop: &Receiver<()>,
) -> Result<Option<Session>, String> {
    match probe(config, client)? {
        Probe::Ready(_) => Ok(Some(Session::Attached)),
        Probe::Absent => {
            if stopped(stop, Duration::ZERO) {
                return Ok(None);
            }
            spawn(config).map(|owned| Some(Session::Owned(owned)))
        }
    }
}

fn spawn(config: &LaunchConfig) -> Result<OwnedRuntime, String> {
    let token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
    let mut command = Command::new(&config.executable);
    command
        .args(&config.args)
        .args(["--host", "127.0.0.1", "--port", &config.port.to_string()])
        .current_dir(&config.working_directory)
        .env("SAI_ROOT", &config.sai_root)
        .env("SAI_UI_DIST", &config.ui_dist)
        .env("SAI_SHUTDOWN_TOKEN", &token)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    let child = command.spawn().map_err(|error| -> String {
        if error.kind() == io::ErrorKind::NotFound {
            "找不到 Python 或指定程式。請安裝 Python，或在 executable 設定完整路徑。".into()
        } else {
            "無法啟動本機服務。請確認 executable、args、working_directory 與執行權限。".into()
        }
    })?;
    Ok(OwnedRuntime {
        child,
        token,
        identity: None,
    })
}

fn refused(error: &reqwest::Error) -> bool {
    let mut cause: Option<&(dyn Error + 'static)> = Some(error);
    while let Some(current) = cause {
        if current
            .downcast_ref::<io::Error>()
            .is_some_and(|error| error.kind() == io::ErrorKind::ConnectionRefused)
        {
            return true;
        }
        cause = current.source();
    }
    false
}

fn probe(config: &LaunchConfig, client: &Client) -> Result<Probe, String> {
    let response = match client.get(format!("{}/v1/status", config.origin())).send() {
        Ok(response) => response,
        Err(error) if refused(&error) => return Ok(Probe::Absent),
        Err(_) => {
            return Err(
                "本機埠沒有及時回應。請檢查設定的 port 與佔用該埠的程式，再重新開啟 Sai。".into(),
            )
        }
    };
    if !response.status().is_success() {
        return Err("這個埠未回傳 Sai 狀態。請改用空閒的 port，或確認既有 Sai 服務正常。".into());
    }
    let mut bytes = Vec::new();
    response
        .take(MAX_STATUS_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "無法讀取本機服務狀態。請檢查佔用該埠的程式。")?;
    if bytes.len() as u64 > MAX_STATUS_BYTES {
        return Err("本機服務狀態過大。請確認該埠執行的是 Sai。".into());
    }
    let status: Status = serde_json::from_slice(&bytes)
        .map_err(|_| "該埠的回應不是有效的 Sai 狀態。請修正 port 或檢查既有服務。")?;
    let identity = status.runtime_identity;
    if !status.ok
        || identity.pid == 0
        || identity.port != config.port
        || identity.started_at.is_empty()
        || identity.workspace_id.is_empty()
    {
        return Err("本機服務的 Sai 身分不完整或埠號不符。請檢查既有服務與 port 設定。".into());
    }
    Ok(Probe::Ready(identity))
}

fn wait_ready(
    owned: &mut OwnedRuntime,
    config: &LaunchConfig,
    client: &Client,
    stop: &Receiver<()>,
    timeout: Duration,
) -> Startup {
    let started = SystemTime::now();
    let deadline = Instant::now() + timeout;
    loop {
        if stopped(stop, Duration::ZERO) {
            return Startup::Cancelled;
        }
        match owned.child.try_wait() {
            Ok(None) => {}
            Ok(Some(status)) if status.code() == Some(EXIT_ALREADY_OPEN) => {
                return Startup::Failed(already_open(config, started))
            }
            Ok(Some(status)) => return Startup::Failed(format!("本機服務啟動後立即結束（{status}）。請確認 Python 已安裝 Sai 相依套件，以及 working_directory 設定正確。")),
            Err(_) => return Startup::Failed("無法讀取子程序狀態。請關閉 Sai 並檢查執行權限。".into()),
        }
        match probe(config, client) {
            Ok(Probe::Ready(identity)) => {
                if identity.pid != owned.child.id() {
                    return Startup::Failed("埠已被另一個服務接管。Sai 只會停止自己啟動的程序。請修正 port 後重新開啟。".into());
                }
                if !matches!(owned.child.try_wait(), Ok(None)) {
                    return Startup::Failed(
                        "本機服務在啟動完成前已結束。請檢查 Python 相依套件。".into(),
                    );
                }
                owned.identity = Some(identity);
                return Startup::Ready;
            }
            Ok(Probe::Absent) => {}
            Err(message) => return Startup::Failed(message),
        }
        if Instant::now() >= deadline {
            return Startup::Failed(
                "本機服務未在 60 秒內就緒。請檢查 Python 相依套件與啟動設定。".into(),
            );
        }
        if stopped(stop, POLL) {
            return Startup::Cancelled;
        }
    }
}

fn already_open(config: &LaunchConfig, started: SystemTime) -> String {
    let file = config.sai_root.join("data.runtimes").join("refused-by.txt");
    // A file from before this start is of another one: this start could not replace it.
    let fresh = std::fs::metadata(&file)
        .and_then(|meta| meta.modified())
        .is_ok_and(|at| at >= started);
    let port = std::fs::read_to_string(file)
        .ok()
        .and_then(|text| text.trim().parse::<u16>().ok())
        .filter(|port| fresh && *port != 0);
    match port {
        Some(port) => format!("Sai 已經在執行。另一個 Sai 正在使用這份資料（連接埠 {port}），所以這一個沒有啟動。請先關閉那一個，再重新開啟。找不到它的視窗或瀏覽器分頁時，重新啟動電腦，再打開 Sai。重新啟動後還是一樣時，請確認 Sai 可以寫入資料旁邊的資料夾 data.runtimes。\n\nSai is already running. Another Sai is using this data (port {port}), so this one did not start. Close that one, then open Sai again. If you cannot find its window or browser tab, restart the computer, then open Sai. If this is still here after that, check that Sai can write to the folder data.runtimes beside your data."),
        None => "Sai 沒有啟動。另一個 Sai 可能正在使用這份資料，但看不出它的連接埠。請先關閉那一個，再重新開啟。找不到它的視窗或瀏覽器分頁時，重新啟動電腦，再打開 Sai。重新啟動後還是一樣時，請確認 Sai 可以寫入資料旁邊的資料夾 data.runtimes。\n\nSai did not start. Another Sai may be using this data, but its port is not known. Close that one, then open Sai again. If you cannot find its window or browser tab, restart the computer, then open Sai. If this is still here after that, check that Sai can write to the folder data.runtimes beside your data.".into(),
    }
}

fn cleanup(
    session: &mut Session,
    config: &LaunchConfig,
    client: &Client,
    report: &impl Fn(Notice),
    stop: &Receiver<()>,
) -> bool {
    let mut close_requested = false;
    if let Session::Owned(owned) = session {
        while let Err(message) = stop_owned(owned, config, client) {
            report(Notice::CleanupFailed(message));
            let _ = stop.recv();
            close_requested = true;
        }
    }
    *session = Session::Attached;
    close_requested
}

fn stop_owned(
    owned: &mut OwnedRuntime,
    config: &LaunchConfig,
    client: &Client,
) -> Result<(), String> {
    if matches!(owned.child.try_wait(), Ok(Some(_))) {
        return Ok(());
    }
    if let (Some(expected), Ok(Probe::Ready(current))) = (&owned.identity, probe(config, client)) {
        if *expected == current {
            let _ = client
                .post(format!("{}/v1/runtime/shutdown", config.origin()))
                .header("Origin", config.origin())
                .header("X-Sai-Shutdown-Token", &owned.token)
                .json(&serde_json::json!({}))
                .send();
        }
    }
    let deadline = Instant::now() + SHUTDOWN_TIMEOUT;
    while Instant::now() < deadline {
        if matches!(owned.child.try_wait(), Ok(Some(_))) {
            return Ok(());
        }
        thread::sleep(POLL);
    }
    owned
        .child
        .kill()
        .map_err(|_| "無法停止 Sai 啟動的服務。請再次關閉視窗以重試。")?;
    let deadline = Instant::now() + SHUTDOWN_TIMEOUT;
    while Instant::now() < deadline {
        if matches!(owned.child.try_wait(), Ok(Some(_))) {
            return Ok(());
        }
        thread::sleep(POLL);
    }
    Err("Sai 啟動的服務尚未結束。請再次關閉視窗以重試。".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, net::TcpListener};

    const HELPER: &str = r#"
import argparse, http.server, json, os, pathlib, threading, time
p = argparse.ArgumentParser()
p.add_argument('mode')
p.add_argument('--host')
p.add_argument('--port', type=int)
a = p.parse_args()
root = pathlib.Path(os.environ['SAI_ROOT'])
(root / 'pid').write_text(str(os.getpid()))
if a.mode == 'exit': raise SystemExit(7)
if a.mode == 'refused':
    (root / 'data.runtimes').mkdir()
    (root / 'data.runtimes' / 'refused-by.txt').write_text('18851')
    raise SystemExit(17)
if a.mode == 'never': time.sleep(120)
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def do_GET(self):
        if a.mode == 'hang': time.sleep(10)
        identity = dict(pid=os.getpid() + (1 if a.mode == 'wrongpid' else 0), started_at='fixture', port=a.port, workspace_id='MOCK', git_commit=None, spec_version=None)
        body = json.dumps(dict(ok=True, runtime_identity=identity)).encode() if a.mode != 'bad' else b'not Sai'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        valid = self.headers.get('Origin') == f'http://127.0.0.1:{a.port}' and self.headers.get('X-Sai-Shutdown-Token') == os.environ['SAI_SHUTDOWN_TOKEN']
        self.send_response(200 if valid else 403)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'{}')
        if valid:
            (root / 'shutdown').write_text('authenticated')
            threading.Thread(target=self.server.shutdown, daemon=True).start()
    def log_message(self, *args): pass
httpd = http.server.ThreadingHTTPServer((a.host, a.port), Handler)
httpd.daemon_threads = True
httpd.serve_forever()
httpd.server_close()
"#;

    struct Fixture {
        config: LaunchConfig,
        child: Option<OwnedRuntime>,
    }

    impl Fixture {
        fn new(mode: &str) -> Self {
            let root = std::env::temp_dir().join(format!("sai-desktop-test-{}", Uuid::new_v4()));
            fs::create_dir_all(&root).unwrap();
            fs::write(root.join("index.html"), "MOCK").unwrap();
            let port = TcpListener::bind("127.0.0.1:0")
                .unwrap()
                .local_addr()
                .unwrap()
                .port();
            assert_ne!(port, 8787);
            Self {
                config: LaunchConfig {
                    executable: "python".into(),
                    args: vec!["-c".into(), HELPER.into(), mode.into()],
                    working_directory: root.clone(),
                    sai_root: root.clone(),
                    ui_dist: root,
                    port,
                },
                child: None,
            }
        }

        fn launch(&mut self) {
            self.child = Some(spawn(&self.config).unwrap());
            let (_send, rx) = mpsc::channel();
            assert!(matches!(
                wait_ready(
                    self.child.as_mut().unwrap(),
                    &self.config,
                    &client(),
                    &rx,
                    Duration::from_secs(10)
                ),
                Startup::Ready
            ));
        }

        fn pid(&self) -> u32 {
            let deadline = Instant::now() + Duration::from_secs(10);
            loop {
                if let Ok(value) = fs::read_to_string(self.config.sai_root.join("pid")) {
                    if let Ok(pid) = value.parse() {
                        return pid;
                    }
                }
                assert!(Instant::now() < deadline, "helper did not start");
                thread::sleep(POLL);
            }
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            if let Some(owned) = &mut self.child {
                let _ = owned.child.kill();
                let _ = owned.child.wait();
            }
            let _ = fs::remove_dir_all(&self.config.sai_root);
        }
    }

    fn client() -> Client {
        Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .timeout(REQUEST_TIMEOUT)
            .build()
            .unwrap()
    }

    fn notices(config: LaunchConfig) -> (Sender<()>, Receiver<Notice>) {
        let (send, receive) = mpsc::channel();
        (
            start(Ok(config), move |notice| {
                let _ = send.send(notice);
            }),
            receive,
        )
    }

    fn next(receive: &Receiver<Notice>) -> Notice {
        receive
            .recv_timeout(Duration::from_secs(15))
            .expect("worker did not report")
    }

    #[cfg(windows)]
    fn alive(pid: u32) -> bool {
        use windows_sys::Win32::{
            Foundation::CloseHandle,
            System::Threading::{
                GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
            },
        };
        unsafe {
            let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if process.is_null() {
                return false;
            }
            let mut code = 0;
            let queried = GetExitCodeProcess(process, &mut code);
            CloseHandle(process);
            assert_ne!(queried, 0);
            code == 259
        }
    }

    #[test]
    fn attached_runtime_survives_close_without_shutdown() {
        let mut fixture = Fixture::new("ready");
        fixture.launch();
        let mut config = fixture.config.clone();
        config.executable = "missing-executable-test".into();
        let (stop, receive) = notices(config);
        assert!(matches!(next(&receive), Notice::Ready(_)));
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        assert!(fixture
            .child
            .as_mut()
            .unwrap()
            .child
            .try_wait()
            .unwrap()
            .is_none());
        assert!(!fixture.config.sai_root.join("shutdown").exists());
        assert!(matches!(
            probe(&fixture.config, &client()),
            Ok(Probe::Ready(_))
        ));
    }

    #[test]
    fn owned_runtime_exits_after_authenticated_shutdown() {
        let fixture = Fixture::new("ready");
        let (stop, receive) = notices(fixture.config.clone());
        assert!(matches!(next(&receive), Notice::Ready(_)));
        let pid = fixture.pid();
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        assert!(!alive(pid));
        assert_eq!(
            fs::read_to_string(fixture.config.sai_root.join("shutdown")).unwrap(),
            "authenticated"
        );
    }

    #[test]
    fn close_during_startup_stops_the_actual_child() {
        let fixture = Fixture::new("never");
        let (stop, receive) = notices(fixture.config.clone());
        let pid = fixture.pid();
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        assert!(!alive(pid));
    }

    #[test]
    fn occupied_non_sai_port_never_spawns_or_stops_listener() {
        let mut fixture = Fixture::new("bad");
        fixture.child = Some(spawn(&fixture.config).unwrap());
        fixture.pid();
        let deadline = Instant::now() + Duration::from_secs(5);
        while matches!(probe(&fixture.config, &client()), Ok(Probe::Absent)) {
            assert!(Instant::now() < deadline);
        }
        let mut config = fixture.config.clone();
        config.executable = "missing-executable-test".into();
        let (stop, receive) = notices(config);
        match next(&receive) {
            Notice::Failed(message) => assert!(message.contains("不是有效的 Sai")),
            _ => panic!("expected an occupied-port error"),
        }
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        assert!(fixture
            .child
            .as_mut()
            .unwrap()
            .child
            .try_wait()
            .unwrap()
            .is_none());
    }

    #[test]
    fn missing_executable_is_a_visible_failure() {
        let mut fixture = Fixture::new("ready");
        fixture.config.executable = "missing-executable-test".into();
        let (stop, receive) = notices(fixture.config.clone());
        match next(&receive) {
            Notice::Failed(message) => assert!(message.contains("找不到 Python")),
            _ => panic!("expected a missing executable error"),
        }
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
    }

    #[test]
    fn unresponsive_listener_is_not_permission_to_spawn() {
        let mut fixture = Fixture::new("hang");
        fixture.child = Some(spawn(&fixture.config).unwrap());
        fixture.pid();
        let address = format!("127.0.0.1:{}", fixture.config.port);
        let deadline = Instant::now() + Duration::from_secs(10);
        while std::net::TcpStream::connect(&address).is_err() {
            assert!(Instant::now() < deadline);
        }
        let mut config = fixture.config.clone();
        config.executable = "missing-executable-test".into();
        let (stop, receive) = notices(config);
        match next(&receive) {
            Notice::Failed(message) => assert!(message.contains("沒有及時回應")),
            _ => panic!("expected a timeout error"),
        }
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        assert!(fixture
            .child
            .as_mut()
            .unwrap()
            .child
            .try_wait()
            .unwrap()
            .is_none());
    }

    #[test]
    fn immediate_close_does_not_leave_a_child() {
        let fixture = Fixture::new("ready");
        let (stop, receive) = notices(fixture.config.clone());
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
        if fixture.config.sai_root.join("pid").exists() {
            assert!(!alive(fixture.pid()));
        }
    }

    #[test]
    fn readiness_pid_mismatch_cleans_up_owned_child() {
        let fixture = Fixture::new("wrongpid");
        let (stop, receive) = notices(fixture.config.clone());
        let pid = fixture.pid();
        match next(&receive) {
            Notice::Failed(message) => assert!(message.contains("另一個服務")),
            _ => panic!("expected an identity collision"),
        }
        assert!(!alive(pid));
        assert!(!fixture.config.sai_root.join("shutdown").exists());
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
    }

    #[test]
    fn child_early_exit_is_reported_without_waiting_for_readiness_deadline() {
        let fixture = Fixture::new("exit");
        let (stop, receive) = notices(fixture.config.clone());
        match next(&receive) {
            Notice::Failed(message) => assert!(message.contains("立即結束")),
            _ => panic!("expected an early exit error"),
        }
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
    }

    #[test]
    fn a_start_refused_by_a_running_sai_names_its_port() {
        let fixture = Fixture::new("refused");
        let (stop, receive) = notices(fixture.config.clone());
        match next(&receive) {
            Notice::Failed(message) => {
                assert!(message.contains("另一個 Sai 正在使用這份資料（連接埠 18851）"));
                assert!(message.contains("Another Sai is using this data (port 18851)"));
            }
            _ => panic!("expected the port of the running Sai"),
        }
        stop.send(()).unwrap();
        assert!(matches!(next(&receive), Notice::Stopped));
    }

    #[test]
    fn a_note_of_an_earlier_refusal_names_no_port() {
        let fixture = Fixture::new("refused");
        let folder = fixture.config.sai_root.join("data.runtimes");
        fs::create_dir_all(&folder).unwrap();
        fs::write(folder.join("refused-by.txt"), "18851").unwrap();
        let later = SystemTime::now() + Duration::from_secs(60);
        assert!(already_open(&fixture.config, later).contains("its port is not known"));
        assert!(already_open(&fixture.config, SystemTime::UNIX_EPOCH).contains("port 18851"));
    }

    #[test]
    fn startup_deadline_and_handle_fallback_are_bounded() {
        let mut fixture = Fixture::new("never");
        fixture.child = Some(spawn(&fixture.config).unwrap());
        let (send, receive) = mpsc::channel();
        let child = fixture.child.as_mut().unwrap();
        assert!(matches!(
            wait_ready(child, &fixture.config, &client(), &receive, Duration::ZERO),
            Startup::Failed(_)
        ));
        stop_owned(child, &fixture.config, &client()).unwrap();
        assert!(child.child.try_wait().unwrap().is_some());
        drop(send);
    }
}
