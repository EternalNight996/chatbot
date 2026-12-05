// 小茄 · Chatbot 总控台桌面端（Tauri 2）
//
// 本轮定位：连接已有控制面的瘦客户端。安装包不自带、也不拉起 sidecar；
// 控制面由计划任务 Chatbot-QD-Start / D:\Chatbot\app 负责。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::process::{Child, Command, Stdio};
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent};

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

const AUTOSTART_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
const AUTOSTART_NAME: &str = "Chatbot";
const DEFAULT_URL: &str = "http://127.0.0.1:18787";
const MEMORY_PORT: u16 = 7999;
const MEMORY_DB_FILE: &str = "memory-eternal.db";

struct Sidecars {
    ccp: Option<Child>,
    memory: Option<Child>,
}

impl Sidecars {
    fn stop(&mut self) {
        for child in [self.ccp.as_mut(), self.memory.as_mut()] {
            if let Some(child) = child {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
        self.ccp = None;
        self.memory = None;
    }
}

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
        .unwrap_or(18787)
}

fn port_open(port: u16) -> bool {
    TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(400),
    )
    .is_ok()
}

fn plain_path(path: PathBuf) -> PathBuf {
    #[cfg(windows)]
    {
        let text = path.to_string_lossy();
        if let Some(rest) = text.strip_prefix(r"\\?\") {
            return PathBuf::from(rest);
        }
    }
    path
}

fn find_resource(app: &AppHandle, name: &str) -> Option<std::path::PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(dir) = app.path().resource_dir() {
        candidates.push(dir.join(name));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("resources").join(name));
            candidates.push(dir.join(name));
        }
    }
    let found = candidates.into_iter().find(|path| path.exists()).map(plain_path);
    sidecar_log(&format!("resource {name}: {:?}", found));
    found
}

fn sidecar_log(message: &str) {
    let path = std::env::temp_dir().join("chatbot-sidecar.log");
    if let Ok(mut file) = fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{}", message);
    }
}

/// 探测端口上是否真的是 memory-eternal，而不是别的服务。
fn memory_health(port: u16) -> bool {
    let mut stream = match TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(500),
    ) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1200)));
    let request = format!(
        "GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        port
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut body = String::new();
    if stream.read_to_string(&mut body).is_err() {
        return false;
    }
    body.starts_with("HTTP/1.1 200") && body.contains("version")
}

/// 用户级 memory-eternal 运行时；安装一次，所有项目共用。
fn shared_memory_runtime(app: &AppHandle) -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Some(local) = std::env::var_os("LOCALAPPDATA") {
        let base = PathBuf::from(local).join("memory-eternal").join("runtime");
        if let Ok(entries) = fs::read_dir(&base) {
            for entry in entries.flatten() {
                let path = entry.path();
                candidates.push(path.clone());
                candidates.push(path.join("package"));
            }
        }
    }
    if let Some(resource) = find_resource(app, "memory-eternal") {
        candidates.push(resource);
    }
    // 兼容旧的 per-app 安装；新安装应落到共享目录。
    if let Ok(local) = app.path().app_local_data_dir() {
        candidates.push(local.join("deps").join("memory-eternal"));
        candidates.push(local.join("deps").join("memory-eternal").join("package"));
        candidates.push(local.join("control-plane").join("deps").join("memory-eternal"));
        candidates.push(local.join("control-plane").join("deps").join("memory-eternal").join("package"));
    }
    candidates.into_iter().find(|root| {
        root.join("node.exe").is_file() && root.join("lib").join("web.js").is_file()
    })
}

fn shared_memory_vault() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE")
        .map(|home| PathBuf::from(home).join(".dsh").join("memory-vault"))
}

/// 复用官方默认实例；没有才启动共享运行时。
fn start_memory_eternal(app: &AppHandle) -> Option<Child> {
    if port_open(MEMORY_PORT) {
        if memory_health(MEMORY_PORT) {
            sidecar_log("memory: official 7999 healthy; reuse");
        } else {
            sidecar_log("memory: 7999 occupied by non-memory service; skip start");
        }
        return None;
    }
    let root = shared_memory_runtime(app)?;
    let node = root.join("node.exe");
    let entry = root.join("lib").join("web.js");
    let vault = shared_memory_vault()?;
    fs::create_dir_all(&vault).ok()?;
    let memory_home = vault.parent()?.to_path_buf();
    fs::create_dir_all(&memory_home).ok()?;
    let logs = vault.join("logs");
    fs::create_dir_all(&logs).ok()?;
    let stdout = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs.join("web-out.log"))
        .ok();
    let stderr = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs.join("web-err.log"))
        .ok();
    let mut cmd = Command::new(&node);
    cmd.arg(&entry)
        .args(["--port", "7999", "--vault"])
        .arg(&vault)
        .env("MEMORY_DB_FILE", MEMORY_DB_FILE)
        .env("DSH_HOME", &memory_home)
        .current_dir(&root);
    if let Some(file) = stdout {
        cmd.stdout(Stdio::from(file));
    } else {
        cmd.stdout(Stdio::null());
    }
    if let Some(file) = stderr {
        cmd.stderr(Stdio::from(file));
    } else {
        cmd.stderr(Stdio::null());
    }
    quiet(&mut cmd);
    let child = match cmd.spawn() {
        Ok(child) => {
            sidecar_log(&format!("memory: spawned pid={}", child.id()));
            Some(child)
        }
        Err(err) => {
            sidecar_log(&format!("memory: spawn failed {err}"));
            None
        }
    };
    // 给引擎一点启动时间，再拉起控制面；控制面自身也有健康重试。
    for _ in 0..40 {
        if port_open(MEMORY_PORT) {
            break;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    child
}

/// 客户端自带控制面：仅在目标端口没有 Chatbot 控制面时启动。
fn start_control_plane(app: &AppHandle, port: u16) -> Option<Child> {
    if control_plane_error(port).is_none() {
        sidecar_log(&format!("ccp: port {port} already healthy; skip"));
        return None;
    }
    let root = find_resource(app, "ccp")?;
    let exe = root.join("ccp.exe");
    if !exe.is_file() {
        sidecar_log(&format!("ccp: missing exe root={:?}", root));
        return None;
    }
    let data = app
        .path()
        .app_local_data_dir()
        .ok()?
        .join("control-plane");
    let mem_vault = shared_memory_vault()?;
    fs::create_dir_all(&data).ok()?;
    fs::create_dir_all(&mem_vault).ok()?;
    let logs = data.join("logs");
    fs::create_dir_all(&logs).ok()?;
    let stdout = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs.join("ccp-out.log"))
        .ok();
    let stderr = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs.join("ccp-err.log"))
        .ok();
    let db = data.join("ccp.db");
    let port_text = port.to_string();
    let mut cmd = Command::new(&exe);
    cmd.args(["--host", "127.0.0.1", "--port"])
        .arg(&port_text)
        .arg("--db")
        .arg(&db)
        .env("CCP_DATA_DIR", &data)
        .env("CCP_DB", &db)
        .env("CCP_PORT", &port_text)
        .env("CCP_HOST", "127.0.0.1")
        .env("CCP_PROVIDER", "external")
        .env("CCP_ONEBOT_URL", "http://127.0.0.1:3010")
            .env("CCP_ONEBOT_TOKEN", "chatbot-local")
            .env("CCP_GATEWAY_HTTP_PORT", "3010")
            .env("CCP_GATEWAY_READY_URL", "http://127.0.0.1:3010/get_login_info")
            .env("CCP_PROVIDER", "external")
        .env("CCP_MOCK", "0")
        .env("CCP_AI_ENABLED", "1")
        .env("CCP_MEMORY_ETERNAL", "1")
        .env(
            "CCP_MEMORY_ETERNAL_URL",
            format!("http://127.0.0.1:{}", MEMORY_PORT),
        )
        .env("CCP_MEMORY_ETERNAL_VAULT", &mem_vault)
        .env("CCP_MEMORY_ETERNAL_DB", MEMORY_DB_FILE)
        .env("CCP_DRIVER_AUTO_START", "0")
        .env("CCP_GATEWAY_FORCE_START", "0")
        .env("CCP_WEB_SEARCH", "1")
        .current_dir(&data);
    if let Some(file) = stdout {
        cmd.stdout(Stdio::from(file));
    } else {
        cmd.stdout(Stdio::null());
    }
    if let Some(file) = stderr {
        cmd.stderr(Stdio::from(file));
    } else {
        cmd.stderr(Stdio::null());
    }
    quiet(&mut cmd);
    match cmd.spawn() {
        Ok(child) => {
            sidecar_log(&format!("ccp: spawned pid={} port={}", child.id(), port));
            Some(child)
        }
        Err(err) => {
            sidecar_log(&format!("ccp: spawn failed {err}"));
            None
        }
    }
}

/// 端口有监听不等于它就是 Chatbot 控制面。先请求 /api/system/info，
/// 确认 200 且响应里带 chatbot-cp，再导航；否则把具体原因留在 splash，
/// 避免直接跳到一个 404 页面。
fn control_plane_error(port: u16) -> Option<String> {
    let mut stream = match TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(600),
    ) {
        Ok(stream) => stream,
        Err(_) => return Some(format!("{port} 无响应")),
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1200)));
    let request = format!(
        "GET /api/system/info HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        port
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return Some(format!("{port} 连接已建立但请求失败"));
    }
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buf.extend_from_slice(&chunk[..n]);
                if buf.len() > 8192 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    let text = String::from_utf8_lossy(&buf);
    let status = text
        .split_whitespace()
        .nth(1)
        .unwrap_or("")
        .to_string();
    if status != "200" {
        return Some(format!("{port} 返回 HTTP {status}，可能不是 Chatbot 控制面"));
    }
    if !text.contains("chatbot-cp") {
        return Some(format!("{port} 有服务但不是 Chatbot 控制面"));
    }
    None
}

fn ui_ready(port: u16) -> bool {
    let mut stream = match TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(600),
    ) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1200)));
    let request = format!(
        "GET / HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        port
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 256];
    match stream.read(&mut buf) {
        Ok(n) if n > 0 => String::from_utf8_lossy(&buf[..n])
            .split_whitespace()
            .nth(1)
            .map(|status| status == "200")
            .unwrap_or(false),
        _ => false,
    }
}

/// 先停留在本地 splash，端口通了再跳转；端口不通时每 2 秒让 splash 显示
/// 可读错误页并继续探测，用户点“重试”后端口一旦恢复仍会自动跳转。
fn probe_and_navigate(app: AppHandle, target: String, port: u16) {
    std::thread::spawn(move || {
        let started = Instant::now();
        let mut last_notice = started;
        loop {
            let elapsed = started.elapsed().as_secs_f64();
            let pct = (8.0 + elapsed * 12.0).min(92.0) as u32;
            let message = if !port_open(port) {
                "正在启动记忆引擎与控制面…"
            } else if control_plane_error(port).is_some() {
                "控制面已启动，正在加载界面…"
            } else {
                "正在进入总控台…"
            };
            if let Some(window) = app.get_webview_window("main") {
                let js = format!(
                    "window.showConnectProgress && window.showConnectProgress({}, {});",
                    pct,
                    serde_json::to_string(message).unwrap_or_else(|_| "\"正在启动…\"".to_string())
                );
                let _ = window.eval(&js);
            }
            if port_open(port) {
                match control_plane_error(port) {
                    None if ui_ready(port) => {
                        if let Some(window) = app.get_webview_window("main") {
                            let local_ui = std::env::var("CCP_DESKTOP_LOCAL_UI")
                                .map(|v| v != "0")
                                .unwrap_or(false);
                            if local_ui {
                                let _ = window.eval("window.location.replace('app/index.html')");
                            } else {
                                let stamp = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0);
                                let sep = if target.contains('?') { '&' } else { '?' };
                                let fresh = format!("{}{}v={}", target, sep, stamp);
                                if let Ok(url) = tauri::Url::parse(&fresh) {
                                    let _ = window.navigate(url);
                                }
                            }
                        }
                        break;
                    }
                    None => {}
                    Some(reason) => {
                        if last_notice.elapsed() >= Duration::from_secs(10) {
                            if let Some(window) = app.get_webview_window("main") {
                                let js = format!(
                                    "window.showConnectError && window.showConnectError({});",
                                    serde_json::to_string(&reason).unwrap_or_else(|_| "\"控制面不是 Chatbot\"".to_string())
                                );
                                let _ = window.eval(&js);
                            }
                            last_notice = Instant::now();
                        }
                    }
                }
            } else if last_notice.elapsed() >= Duration::from_secs(10) {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.eval(
                        "window.showConnectError && window.showConnectError('控制面还未就绪，客户端会继续重试');",
                    );
                }
                last_notice = Instant::now();
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    });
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
    let update_url = format!("{}/api/desktop/update", desktop_url().trim_end_matches('/'));
    let out = quiet(Command::new("curl.exe").args(["-s", "-m", "8", update_url.as_str()])).output();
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

#[tauri::command]
async fn open_memory_window(app: AppHandle) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("memory") {
        let _ = w.show();
        let _ = w.set_focus();
        return Ok(());
    }
    let url: tauri::Url = "http://127.0.0.1:18794/".parse().map_err(|e| format!("{e}"))?;
    tauri::WebviewWindowBuilder::new(&app, "memory", tauri::WebviewUrl::External(url))
        .title("memory-eternal · 记忆")
        .inner_size(1200.0, 820.0)
        .build()
        .map(|_| ())
        .map_err(|e| format!("{e}"))
}

#[tauri::command]
async fn open_8787_window(app: AppHandle) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("manage8787") {
        let _ = w.show();
        let _ = w.set_focus();
        return Ok(());
    }
    let url: tauri::Url = "http://127.0.0.1:8787/".parse().map_err(|e| format!("{e}"))?;
    tauri::WebviewWindowBuilder::new(&app, "manage8787", tauri::WebviewUrl::External(url))
        .title("Chatbot 主控 · 8787")
        .inner_size(1280.0, 860.0)
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn open_external(url: String) -> Result<(), String> {
    if !(url.starts_with("http://127.0.0.1:") || url.starts_with("http://localhost:") || url.starts_with("https://")) {
        return Err("blocked_url".into());
    }
    let mut cmd = Command::new("cmd");
    cmd.args(["/C", "start", "", &url]);
    quiet(&mut cmd)
        .spawn()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let target = desktop_url();
            let target_port = url_port(&target);
            let memory = start_memory_eternal(app.handle());
            let ccp = start_control_plane(app.handle(), target_port);
            app.manage(Mutex::new(Sidecars { ccp, memory }));
            probe_and_navigate(app.handle().clone(), target, target_port);

            // 托盘菜单
            let show = MenuItem::with_id(app, "show", "显示主界面", true, None::<&str>)?;
            let home = MenuItem::with_id(app, "home", "返回总控台", true, None::<&str>)?;
            let auto = MenuItem::with_id(
                app,
                "autostart",
                if autostart_enabled() { "开机自启：开" } else { "开机自启：关" },
                true,
                None::<&str>,
            )?;
            let update = MenuItem::with_id(app, "update", "检查更新", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &home, &auto, &update, &quit])?;
            let icon = app.default_window_icon().cloned();
            let _tray = TrayIconBuilder::new()
                .menu(&menu)
                .show_menu_on_left_click(false)
                .icon(icon.unwrap())
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        let app = tray.app_handle();
                        if let Some(w) = app.get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.unminimize();
                            let _ = w.set_focus();
                        }
                    }
                })
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(w) = app.get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.set_focus();
                        }
                    }
                    "home" => {
                        if let Some(w) = app.get_webview_window("main") {
                            if let Ok(url) = tauri::Url::parse(&desktop_url()) {
                                let _ = w.navigate(url);
                            }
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
        .invoke_handler(tauri::generate_handler![open_external, open_memory_window, open_8787_window])
        .build(tauri::generate_context!())
        .expect("failed to build tauri app")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app.try_state::<Mutex<Sidecars>>() {
                    if let Ok(mut sidecars) = state.lock() {
                        sidecars.stop();
                    }
                }
            }
        });
}
