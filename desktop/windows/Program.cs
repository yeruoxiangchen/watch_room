using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using Microsoft.VisualBasic.ApplicationServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace WatchRoom {
    internal static class Campus {
        public const string Home = "https://10.102.33.100:19843/";
        public static string StartUrl(string argument) {
            const string prefix = "watchroom://join/";
            Guid id;
            if (argument != null && argument.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) &&
                Guid.TryParseExact(argument.Substring(prefix.Length), "D", out id))
                return Home + "?invite=" + id.ToString("D");
            return Home;
        }
        public static bool IsCampus(string value) {
            Uri uri;
            return Uri.TryCreate(value, UriKind.Absolute, out uri) && uri.Scheme == "https" &&
                uri.Host == "10.102.33.100" && uri.Port == 19843 && uri.UserInfo.Length == 0;
        }
    }

    internal sealed class DesktopApp : WindowsFormsApplicationBase {
        public DesktopApp() { IsSingleInstance = true; EnableVisualStyles = true; }
        protected override void OnCreateMainForm() {
            MainForm = new Player(Campus.StartUrl(CommandLineArgs.Count == 1 ? CommandLineArgs[0] : null));
        }
        protected override void OnStartupNextInstance(StartupNextInstanceEventArgs e) {
            base.OnStartupNextInstance(e);
            e.BringToForeground = true;
            if (e.CommandLine.Count == 1) ((Player)MainForm).OpenInvite(Campus.StartUrl(e.CommandLine[0]));
        }
        [STAThread]
        public static void Main(string[] args) {
            CoreWebView2Environment.SetLoaderDllFolderPath(AppDomain.CurrentDomain.BaseDirectory);
            new DesktopApp().Run(args);
        }
    }

    internal sealed class Player : Form {
        readonly WebView2 web = new WebView2();
        readonly FlowLayoutPanel bar = new FlowLayoutPanel();
        readonly Label message = new Label();
        readonly Button compact;
        string destination;
        bool small;
        Rectangle previous;
        FormWindowState previousState;
        bool full;
        FormBorderStyle border;
        FormWindowState beforeFull;
        Rectangle beforeFullBounds;

        public Player(string uri) {
            destination = uri;
            Text = "同映 · 校园观影";
            StartPosition = FormStartPosition.CenterScreen;
            Size = new Size(1150, 800);
            MinimumSize = new Size(440, 340);
            Font = new Font("Microsoft YaHei UI", 9);
            web.Dock = DockStyle.Fill;
            bar.Dock = DockStyle.Top;
            bar.AutoSize = true;
            bar.WrapContents = true;
            AddButton("大厅", (s,e) => OpenInvite(Campus.Home));
            AddButton("重新连接", (s,e) => {
                if (web.CoreWebView2 != null) web.CoreWebView2.Navigate(destination);
            });
            var pin = new CheckBox { Text = "置顶", Appearance = Appearance.Button, AutoSize = true };
            pin.CheckedChanged += (s,e) => TopMost = pin.Checked;
            bar.Controls.Add(pin);
            compact = AddButton("小窗", (s,e) => ToggleCompact());
            message.AutoSize = true;
            message.Padding = new Padding(4,7,4,4);
            message.Text = "正在打开校园观影服务…";
            bar.Controls.Add(message);
            Controls.Add(web);
            Controls.Add(bar);
            Shown += async (s,e) => {
                try {
                    var profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                        "WatchRoom", "BrowserProfile");
                    var env = await CoreWebView2Environment.CreateAsync(null, profile);
                    await web.EnsureCoreWebView2Async(env);
                    web.AllowExternalDrop = true;
                    var core = web.CoreWebView2;
                    core.Settings.UserAgent += " WatchRoomDesktop/1.0";
                    core.NavigationStarting += (sender, ev) => {
                        if (!Campus.IsCampus(ev.Uri)) { ev.Cancel = true; return; }
                        destination = ev.Uri;
                    };
                    core.NewWindowRequested += (sender, ev) => {
                        ev.Handled = true;
                        Uri link;
                        if (ev.IsUserInitiated && Uri.TryCreate(ev.Uri, UriKind.Absolute, out link) &&
                            (link.Scheme == "https" || link.Scheme == "http")) OpenBrowser(link.AbsoluteUri);
                    };
                    core.PermissionRequested += (sender, ev) => {
                        if (ev.PermissionKind == CoreWebView2PermissionKind.Microphone && !Campus.IsCampus(ev.Uri))
                            ev.State = CoreWebView2PermissionState.Deny;
                    };
                    core.ContainsFullScreenElementChanged += (sender, ev) => SetFull(core.ContainsFullScreenElement);
                    core.NavigationCompleted += (sender, ev) => {
                        message.Text = ev.IsSuccess ? "" : "连接失败：" + ev.WebErrorStatus + "。请检查校园网和校园证书后重新连接。";
                        if (ev.IsSuccess) ApplyCompact();
                    };
                    core.Navigate(destination);
                } catch (WebView2RuntimeNotFoundException) {
                    message.Text = "需要 Microsoft Edge WebView2 运行时";
                    AddButton("获取 WebView2", (sender, ev) => OpenBrowser("https://developer.microsoft.com/microsoft-edge/webview2/"));
                } catch (Exception err) { message.Text = "启动失败：" + err.Message; }
            };
        }
        void OpenBrowser(string uri) {
            try { Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true }); }
            catch (Exception e) { message.Text = e.Message; }
        }
        Button AddButton(string name, EventHandler onClick) {
            var button = new Button { Text = name, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink };
            button.Click += onClick;
            bar.Controls.Add(button);
            return button;
        }
        public void OpenInvite(string url) {
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            if (destination == url) return;
            if (destination.Contains("?room=") && MessageBox.Show(this, "离开当前房间？语音将同时断开。",
                "同映", MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            destination = url;
            if (web.CoreWebView2 != null) web.CoreWebView2.Navigate(url);
        }
        void ToggleCompact() {
            if (!small) {
                previousState = WindowState;
                previous = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                WindowState = FormWindowState.Normal;
                Size = new Size(600, 450);
            } else { Bounds = previous; WindowState = previousState; }
            small = !small;
            compact.Text = small ? "恢复窗口" : "小窗";
            ApplyCompact();
        }
        async void ApplyCompact() {
            if (web.CoreWebView2 == null || !Campus.IsCampus(web.CoreWebView2.Source)) return;
            try { await web.CoreWebView2.ExecuteScriptAsync(
                "document.documentElement.classList.toggle('desktop-compact'," + (small ? "true" : "false") + ")"); }
            catch (InvalidOperationException) { /* Window closed or navigation replaced the page. */ }
        }
        void SetFull(bool enable) {
            if (full == enable) return;
            full = enable;
            if (enable) {
                border = FormBorderStyle; beforeFull = WindowState;
                beforeFullBounds = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                var screen = Screen.FromControl(this).Bounds;
                WindowState = FormWindowState.Normal; FormBorderStyle = FormBorderStyle.None;
                Bounds = screen; bar.Hide();
            } else {
                FormBorderStyle = border; Bounds = beforeFullBounds;
                WindowState = beforeFull; bar.Show();
            }
        }
    }
}
