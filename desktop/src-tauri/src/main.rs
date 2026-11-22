// 小茄 · Chatbot 总控台桌面端（Tauri 2）
//
// 能力：sidecar 拉起、托盘、关闭到托盘、开机自启、检查更新
use std::net::TcpStream;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{Manager, RunEvent};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn quiet(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

struct Sidecar(Mutex<Option<Child>>);

const AUTOSTART_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
const AUTOSTART_NAME: &str = "Chatbot";
const DEFAULT_URL: &str = "http://127.0.0.1:8787";

fn desktop_url() -> String {
    std::env::var("CCP_DESKTOP_URL")
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| DEFAULT_URL.to_string())
}

fn url_port(url: &str) -> u16 {
    tauri::Url::parse(url)
        .ok()
        .and_then(|parsed| parsed.port_or_known_default())
        .unwrap_or(8787)
}

fn port_open(port: u16) -> bool {
    TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(400),
    )
    .is_ok()
}

fn wait_port(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if port_open(port) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(300));
    }
    false
}

fn find_ccp() -> Option<std::path::PathBuf> {
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(dir) = std::env::current_exe() {
        if let Some(parent) = dir.parent() {
            candidates.push(parent.join("ccp.exe"));
            candidates.push(parent.join("ccp").join("ccp.exe"));
            candidates.push(parent.join("resources").join("ccp").join("ccp.exe"));
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        candidates.push(cwd.join("dist").join("ccp").join("ccp.exe"));
        candidates.push(cwd.join("desktop").join("dist").join("ccp").join("ccp.exe"));
    }
    candidates.into_iter().find(|p| p.exists())
}

fn data_dir() -> String {
    std::env::var("APPDATA")
        .map(|p| format!("{}{}Chatbot{}data", p, std::path::MAIN_SEPARATOR, std::path::MAIN_SEPARATOR))
        .unwrap_or_default()
}

fn spawn_ccp(preferred: Option<std::path::PathBuf>) -> Option<Child> {
    if port_open(8787) {
        return None;
    }
    let data = data_dir();
    let candidate = preferred.filter(|p| p.exists()).or_else(find_ccp);
    if let Some(ccp_exe) = candidate {
        let mut cmd = Command::new(ccp_exe);
        cmd.args(["--host", "127.0.0.1", "--port", "8787"])
            .env("CCP_MOCK", "0")
            .env("CCP_PROVIDER", "embedded")
            .env("CCP_ONEBOT_URL", "http://127.0.0.1:3000")
            .env("CCP_GATEWAY_READY_URL", "http://127.0.0.1:3000/get_login_info")
            .env("CCP_GATEWAY_ADMIN_URL", "http://127.0.0.1:5099")
            .env("CCP_GATEWAY_ADMIN_USER", "admin")
            .env("CCP_DATA_DIR", data.clone());
        // 口令只来自运行环境，绝不内置默认值；空值同样不下发给子进程。
        match std::env::var("CCP_GATEWAY_ADMIN_PASSWORD") {
            Ok(password) if !password.is_empty() => {
                cmd.env("CCP_GATEWAY_ADMIN_PASSWORD", password);
            }
            _ => {
                cmd.env_remove("CCP_GATEWAY_ADMIN_PASSWORD");
            }
        }
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
        return quiet(&mut cmd).spawn().ok();
    }
    for python in ["python.exe", "pythonw.exe", "python3.exe"] {
        if let Ok(child) = quiet(Command::new(python)
            .args(["-m", "ccp", "--host", "127.0.0.1", "--port", "8787"])
            .env("CCP_MOCK", "0")
            .env("CCP_DATA_DIR", data.clone()))
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
        {
            return Some(child);
        }
    }
    None
}

fn autostart_enabled() -> bool {
    quiet(Command::new("reg")
        .args(["query", AUTOSTART_KEY, "/v", AUTOSTART_NAME]))
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

fn set_autostart(enabled: bool) {
    let exe = std::env::current_exe().unwrap_or_default();
    if enabled {
        let _ = quiet(Command::new("reg")
            .args([
                "add",
                AUTOSTART_KEY,
                "/v",
                AUTOSTART_NAME,
                "/t",
                "REG_SZ",
                "/d",
                &format!("\"{}\"", exe.display()),
                "/f",
            ]))
            .status();
    } else {
        let _ = quiet(Command::new("reg")
            .args(["delete", AUTOSTART_KEY, "/v", AUTOSTART_NAME, "/f"]))
            .status();
    }
}

fn check_update() {
    let out = quiet(Command::new("curl.exe")
        .args(["-s", "-m", "8", "http://127.0.0.1:8787/api/desktop/update"]))
        .output();
    if let Ok(out) = out {
        let text = String::from_utf8_lossy(&out.stdout).to_string();
        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&text) {
            let latest = v.get("latest").and_then(|x| x.as_str()).unwrap_or("");
            let url = v.get("url").and_then(|x| x.as_str()).unwrap_or("");
            let newer = v.get("newer").and_then(|x| x.as_bool()).unwrap_or(false);
            if newer && !url.is_empty() {
                let _ = quiet(Command::new("cmd").args(["/c", "start", "", url])).status();
            } else {
                let _ = latest;
            }
        }
    }
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let target = desktop_url();
            let target_port = url_port(&target);
            let resource_ccp = app
                .path()
                .resource_dir()
                .ok()
                .map(|p| p.join("ccp").join("ccp.exe"))
                .filter(|p| p.exists());
            let child = if target == DEFAULT_URL {
                spawn_ccp(resource_ccp)
            } else {
                None
            };
            wait_port(target_port, Duration::from_secs(30));
            app.manage(Sidecar(Mutex::new(child)));
            if target != DEFAULT_URL {
                if let Ok(url) = tauri::Url::parse(&target) {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.navigate(url);
                    }
                }
            }

            // 托盘菜单
            let show = MenuItem::with_id(app, "show", "显示主界面", true, None::<&str>)?;
            let auto = MenuItem::with_id(
                app,
                "autostart",
                if autostart_enabled() { "开机自启：开" } else { "开机自启：关" },
                true,
                None::<&str>,
            )?;
            let update = MenuItem::with_id(app, "update", "检查更新", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &auto, &update, &quit])?;
            let icon = app.default_window_icon().cloned();
            let _tray = TrayIconBuilder::new()
                .menu(&menu)
                .show_menu_on_left_click(false)
                .icon(icon.unwrap())
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(w) = app.get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.set_focus();
                        }
                    }
                    "autostart" => {
                        set_autostart(!autostart_enabled());
                    }
                    "update" => check_update(),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("failed to build tauri app")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app_handle.try_state::<Sidecar>() {
                    if let Ok(mut guard) = state.0.lock() {
                        if let Some(mut child) = guard.take() {
                            let _ = child.kill();
                        }
                    }
                }
            }
        });
}