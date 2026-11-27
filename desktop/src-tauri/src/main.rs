// 小茄 · Chatbot 总控台桌面端（Tauri 2）
//
// 本轮定位：连接已有控制面的瘦客户端。安装包不自带、也不拉起 sidecar；
// 控制面由计划任务 Chatbot-QD-Start / D:\Chatbot\app 负责。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::TcpStream;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager};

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

/// 8787 有监听不等于它就是 Chatbot 控制面。先请求 /api/system/info，
/// 确认 200 且响应里带 chatbot-cp，再导航；否则把具体原因留在 splash，
/// 避免直接跳到一个 404 页面。
fn control_plane_error(port: u16) -> Option<String> {
    let mut stream = match TcpStream::connect_timeout(
        &format!("127.0.0.1:{}", port).parse().unwrap(),
        Duration::from_millis(600),
    ) {
        Ok(stream) => stream,
        Err(_) => return Some("8787 无响应".to_string()),
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1200)));
    let request = format!(
        "GET /api/system/info HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        port
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return Some("8787 连接已建立但请求失败".to_string());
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
        return Some(format!("8787 返回 HTTP {}，可能不是 Chatbot 控制面", status));
    }
    if !text.contains("chatbot-cp") {
        return Some("8787 有服务但不是 Chatbot 控制面".to_string());
    }
    None
}

/// 先停留在本地 splash，端口通了再跳转；端口不通时每 2 秒让 splash 显示
/// 可读错误页并继续探测，用户点“重试”后端口一旦恢复仍会自动跳转。
fn probe_and_navigate(app: AppHandle, target: String, port: u16) {
    std::thread::spawn(move || {
        let mut last_notice = Instant::now() - Duration::from_secs(10);
        loop {
            if port_open(port) {
                match control_plane_error(port) {
                    None => {
                        if let Some(window) = app.get_webview_window("main") {
                            if let Ok(url) = tauri::Url::parse(&target) {
                                let _ = window.navigate(url);
                            }
                        }
                        break;
                    }
                    Some(reason) => {
                        if last_notice.elapsed() >= Duration::from_secs(2) {
                            if let Some(window) = app.get_webview_window("main") {
                                let js = format!(
                                    "window.showConnectError && window.showConnectError({});",
                                    serde_json::to_string(&reason).unwrap_or_else(|_| "\"8787 不是 Chatbot 控制面\"".to_string())
                                );
                                let _ = window.eval(&js);
                            }
                            last_notice = Instant::now();
                        }
                    }
                }
            } else if last_notice.elapsed() >= Duration::from_secs(2) {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.eval(
                        "window.showConnectError && window.showConnectError('控制面未启动或 8787 无响应');",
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

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let target = desktop_url();
            let target_port = url_port(&target);
            probe_and_navigate(app.handle().clone(), target, target_port);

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
        .run(|_, _| {});
}
