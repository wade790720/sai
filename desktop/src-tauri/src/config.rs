use serde::Deserialize;
use std::{
    env, fs,
    path::{Path, PathBuf},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ConfigFile {
    version: u32,
    executable: String,
    args: Vec<String>,
    working_directory: PathBuf,
    sai_root: PathBuf,
    port: u16,
    ui_dist: Option<PathBuf>,
}

#[derive(Clone)]
pub(crate) struct LaunchConfig {
    pub executable: String,
    pub args: Vec<String>,
    pub working_directory: PathBuf,
    pub sai_root: PathBuf,
    pub port: u16,
    pub ui_dist: PathBuf,
}

impl LaunchConfig {
    pub fn origin(&self) -> String {
        format!("http://127.0.0.1:{}", self.port)
    }

    pub fn load(path: &Path, resources: &Path) -> Result<Self, String> {
        let bytes = fs::read(path).map_err(|_| "無法讀取啟動設定。請確認設定檔存在且可讀取。")?;
        if bytes.len() > 64 * 1024 {
            return Err("啟動設定過大。請使用 README 中的設定格式。".into());
        }
        let file: ConfigFile = serde_json::from_slice(&bytes)
            .map_err(|_| "啟動設定格式錯誤。請確認 JSON 欄位與 README 相符。")?;
        let isolated = env::var("SAI_REQUIRE_ISOLATED_ROOT").as_deref() == Ok("1")
            || env::var("SAI_AUTOSTART").as_deref() == Ok("isolated");
        Self::validate(file, resources, isolated)
    }

    fn validate(file: ConfigFile, resources: &Path, isolated: bool) -> Result<Self, String> {
        if file.version != 1 {
            return Err("不支援這個啟動設定版本。請使用 version 1。".into());
        }
        if file.port == 0 || (isolated && file.port == 8787) {
            return Err("埠號不可為 0；隔離測試不可使用 8787。請修改設定的 port。".into());
        }
        if file.executable.trim().is_empty() || file.executable.contains('\0') {
            return Err("未指定可執行程式。請設定 Python 的完整路徑或 python。".into());
        }
        if file.args.iter().any(|arg| {
            arg == "--host"
                || arg == "--port"
                || arg.starts_with("--host=")
                || arg.starts_with("--port=")
                || arg.contains('\0')
        }) {
            return Err("args 不可包含 --host 或 --port。請使用設定的 port 欄位。".into());
        }
        for directory in [&file.working_directory, &file.sai_root] {
            if !directory.is_absolute() || !directory.is_dir() {
                return Err(
                    "程式或資料目錄不存在。請修正 working_directory 與 sai_root 的絕對路徑。"
                        .into(),
                );
            }
        }
        let ui_dist = file.ui_dist.unwrap_or_else(|| resources.join("ui"));
        if !ui_dist.is_absolute() || !ui_dist.join("index.html").is_file() {
            return Err("找不到介面檔案。請重新安裝 Sai，或修正 ui_dist 的絕對路徑。".into());
        }
        Ok(Self {
            executable: file.executable,
            args: file.args,
            working_directory: file.working_directory,
            sai_root: file.sai_root,
            port: file.port,
            ui_dist,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn isolation_rejects_owner_port_before_paths_are_accessed() {
        let file = ConfigFile {
            version: 1,
            executable: "python".into(),
            args: vec![],
            working_directory: PathBuf::new(),
            sai_root: PathBuf::new(),
            port: 8787,
            ui_dist: None,
        };
        assert!(LaunchConfig::validate(file, Path::new("missing"), true)
            .err()
            .unwrap()
            .contains("8787"));
    }
}
