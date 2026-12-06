using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Runtime.InteropServices;
using Microsoft.VisualBasic.ApplicationServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace WatchRoom {
    internal sealed class DesktopApp : WindowsFormsApplicationBase {
        internal static readonly string DataFolder = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "WatchRoom");

        public DesktopApp() { IsSingleInstance = true; EnableVisualStyles = true; }
        protected override void OnCreateMainForm() {
            MainForm = new Player(Campus.StartUrl(CommandLineArgs.Count == 1 ? CommandLineArgs[0] : null) ?? Campus.Home);
        }
        protected override void OnStartupNextInstance(StartupNextInstanceEventArgs e) {
            base.OnStartupNextInstance(e);
            e.BringToForeground = true;
            if (e.CommandLine.Count == 1) ((Player)MainForm).OpenInvite(Campus.StartUrl(e.CommandLine[0]));
        }
        [STAThread]
        public static void Main(string[] args) {
            FileStream installationLease;
            try {
                Directory.CreateDirectory(DataFolder);
                // Launchers may coexist for single-instance forwarding. Setup requires exclusive access.
                installationLease = new FileStream(Path.Combine(DataFolder, "installation.lock"),
                    FileMode.OpenOrCreate, FileAccess.Read, FileShare.Read);
            } catch (IOException err) {
                MessageBox.Show("无法打开客户端目录，请等安装或卸载结束后重试。\n" + err.Message, "同映");
                return;
            } catch (UnauthorizedAccessException err) {
                MessageBox.Show("当前 Windows 用户无法访问客户端目录。\n" + err.Message, "同映");
                return;
            }
            using (installationLease) {
                CoreWebView2Environment.SetLoaderDllFolderPath(AppDomain.CurrentDomain.BaseDirectory);
                new DesktopApp().Run(args);
            }
        }
    }

    internal sealed class Player : Form {
        readonly LivePlayer livePlayer=new LivePlayer();
        WebView2 web;
        CoreWebView2MemoryUsageTargetLevel? appliedMemoryTarget;
        ulong navigationId;
        WebView2 refreshing;
        bool initializing, loaded, needsRestart, recoveryQueued, recoveryPaused, closing;
        readonly Stopwatch recoveryClock = Stopwatch.StartNew();
        long lastRepairMs = -60000;
        readonly Button runtime;
        readonly FlowLayoutPanel bar = new FlowLayoutPanel();
        readonly Label message = new Label();
        readonly Button compact;
        readonly ToolTip toolbarTips = new ToolTip();
        readonly Font symbolFont = new Font("Segoe MDL2 Assets", 12);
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
            bar.Dock = DockStyle.Top;
            bar.AutoSize = true;
            bar.WrapContents = true;
            bar.BackColor = Color.FromArgb(24, 29, 32);
            bar.ForeColor = Color.Gainsboro;
            bar.Padding = new Padding(5, 2, 5, 2);
            AddIcon("大厅", "\uE80F", (s,e) => OpenInvite(Campus.Home));
            AddIcon("重新连接", "\uE72C", async (s,e) => await Reconnect());
            runtime = AddButton("获取 WebView2", (s,e) => OpenBrowser("https://developer.microsoft.com/microsoft-edge/webview2/"));
            runtime.Visible = false;
            var pin = new CheckBox { Text = "\uE718", Appearance = Appearance.Button, TextAlign = ContentAlignment.MiddleCenter };
            StyleIcon(pin, "窗口置顶");
            pin.FlatAppearance.BorderSize = 0;
            pin.FlatAppearance.CheckedBackColor = Color.FromArgb(68, 85, 84);
            pin.CheckedChanged += (s,e) => {
                TopMost = pin.Checked;
                toolbarTips.SetToolTip(pin, pin.Checked ? "取消置顶" : "窗口置顶");
            };
            bar.Controls.Add(pin);
            compact = AddIcon("小窗", "\uE8A7", (s,e) => ToggleCompact());
            message.AutoSize = true;
            message.Padding = new Padding(4,7,4,4);
            message.Text = "正在打开校园观影服务…";
            bar.Controls.Add(message);
            Controls.Add(bar);
            Shown += async (s,e) => await CreateView();
            Resize += (s,e) => ApplyMemoryPolicy();
        }
        void DropView() {
            livePlayer.Dispose();
            loaded = false;
            refreshing = null;
            appliedMemoryTarget = null;
            var previousView = web;
            web = null;
            if (previousView != null) {
                Controls.Remove(previousView);
                previousView.Dispose();
            }
        }
        protected override void OnFormClosed(FormClosedEventArgs e) {
            closing = true;
            DropView();
            toolbarTips.Dispose();
            base.OnFormClosed(e);
        }
        protected override void Dispose(bool disposing) {
            base.Dispose(disposing);
            if (disposing) symbolFont.Dispose();
        }
        async Task CreateView() {
            if (closing || initializing) return;
            initializing = true;
            needsRestart = false;
            runtime.Visible = false;
            SetFull(false);
            DropView();
            var view = new WebView2 { Dock = DockStyle.Fill };
            web = view;
            Controls.Add(view);
            view.BringToFront();
            message.Text = "正在连接…";
            try {
                var profile = Path.Combine(DesktopApp.DataFolder, "BrowserProfile");
                var env = await CoreWebView2Environment.CreateAsync(null, profile);
                if (closing || web != view) return;
                await view.EnsureCoreWebView2Async(env);
                if (closing || web != view) return;
                view.AllowExternalDrop = true;
                var core = view.CoreWebView2;
                core.Settings.UserAgent += " WatchRoomDesktop/1.3";
                core.ProcessFailed += (sender, ev) => {
                    var kind = ev.ProcessFailedKind;
                    if (web != view || closing) return;
                    if (kind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive) {
                        needsRestart = true;
                        message.Text = "画面长时间无响应，可点重新连接恢复。";
                        return;
                    }
                    if (kind != CoreWebView2ProcessFailedKind.BrowserProcessExited &&
                        kind != CoreWebView2ProcessFailedKind.RenderProcessExited) return;
                    needsRestart |= kind == CoreWebView2ProcessFailedKind.BrowserProcessExited;
                    loaded = false;
                    if (recoveryPaused || recoveryQueued) return;
                    if (recoveryClock.ElapsedMilliseconds - lastRepairMs < 30000) {
                        recoveryPaused = true;
                        message.Text = "播放窗口连续异常，请点重新连接。";
                        return;
                    }
                    recoveryQueued = true;
                    lastRepairMs = recoveryClock.ElapsedMilliseconds;
                    BeginInvoke(new Action(async () => {
                        recoveryQueued = false;
                        if (!closing && web == view && !recoveryPaused) await Reconnect();
                    }));
                };
                core.WebMessageReceived += (s, ev) => livePlayer.Receive(core,ev);
                await core.AddScriptToExecuteOnDocumentCreatedAsync("if(top===self && location.origin==='https://10.102.33.100:19843')document.addEventListener('DOMContentLoaded',()=>document.documentElement.dataset.liveBridge='desktop',{once:true});");
                core.NavigationStarting += (sender, ev) => {
                    if (closing || web != view || !Campus.IsCampus(ev.Uri)) { ev.Cancel = true; return; }
                    livePlayer.Dispose();
                    navigationId = ev.NavigationId;
                    destination = ev.Uri;
                    ApplyMemoryPolicy(ev.Uri);
                    loaded = false;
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
                    if (web != view || closing || navigationId != ev.NavigationId) return;
                    loaded = ev.IsSuccess;
                    if (loaded) needsRestart = false;
                    message.Text = loaded ? "" : ErrorMessage(ev.WebErrorStatus);
                    if (loaded) { ApplyCompact(); ApplyMemoryPolicy(); }
                };
                core.Navigate(destination);
            } catch (WebView2RuntimeNotFoundException) {
                if (!closing) { message.Text = "需要安装 Microsoft Edge WebView2，再点重新连接。"; runtime.Visible = true; }
            } catch (Exception err) { if (!closing) message.Text = "启动失败：" + err.Message; }
            finally { initializing = false; }
        }
        static string ErrorMessage(CoreWebView2WebErrorStatus error) {
            string code = error.ToString();
            if (code.Contains("Certificate")) return "校园证书校验失败：" + code + "。请检查证书和系统时间。";
            if (code == "Disconnected" || code == "CannotConnect" || code == "Timeout")
                return "无法连接观影服务，请检查校园网连接后重试（" + code + "）。";
            return "连接失败：" + code;
        }
        async Task Reconnect() {
            if (closing || initializing) return;
            recoveryPaused = false;
            var view = web;
            try {
                if (needsRestart || view == null || view.CoreWebView2 == null) { await CreateView(); return; }
                var core = view.CoreWebView2;
                if (loaded && Campus.RoomId(core.Source).HasValue) {
                    if (refreshing == view) return;
                    var startedAt = navigationId;
                    refreshing = view;
                    string result;
                    try {
                        result = await core.ExecuteScriptAsync(
                            "typeof refreshRoomConnection === 'function' && refreshRoomConnection()");
                    } finally {
                        if (refreshing == view) refreshing = null;
                    }
                    if (closing || view != web || startedAt != navigationId || result == "true") return;
                }
                core.Navigate(destination);
            } catch (Exception err) {
                if (!closing && web == view) { needsRestart = true; message.Text = "请重新连接：" + err.Message; }
            }
        }
        void ApplyMemoryPolicy(string navigatingTo = null) {
            if (closing || (!loaded && navigatingTo == null) || needsRestart || web == null) return;
            try {
                var core = web.CoreWebView2;
                var target = WindowState == FormWindowState.Minimized && Campus.IsIdlePage(navigatingTo ?? core.Source)
                    ? CoreWebView2MemoryUsageTargetLevel.Low : CoreWebView2MemoryUsageTargetLevel.Normal;
                if (target == appliedMemoryTarget) return;
                core.MemoryUsageTargetLevel = target;
                appliedMemoryTarget = target;
            } catch (NotImplementedException) { /* Older Evergreen Runtime. */ }
              catch (InvalidOperationException) { /* View is exiting. */ }
              catch (COMException) { /* Runtime is transitioning. */ }
        }
        void OpenBrowser(string uri) {
            try { Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true }); }
            catch (Exception e) { message.Text = e.Message; }
        }
        void StyleIcon(ButtonBase control, string label) {
            control.AutoSize = false;
            control.Size = new Size(38, 32);
            control.Margin = new Padding(1);
            control.Font = symbolFont;
            control.FlatStyle = FlatStyle.Flat;
            control.BackColor = bar.BackColor;
            control.ForeColor = bar.ForeColor;
            control.AccessibleName = label;
            toolbarTips.SetToolTip(control, label);
        }
        Button AddIcon(string label, string glyph, EventHandler onClick) {
            var button = AddButton(glyph, onClick);
            StyleIcon(button, label);
            button.FlatAppearance.BorderSize = 0;
            return button;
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
            if (url == null || destination == url || Campus.SameRoom(destination, url)) return;
            if (destination.Contains("?room=") && MessageBox.Show(this, "离开当前房间？语音将同时断开。",
                "同映", MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            destination = url;
            if (needsRestart) { _ = CreateView(); return; }
            if (web?.CoreWebView2 != null) web.CoreWebView2.Navigate(url);
        }
        void ToggleCompact() {
            if (!small) {
                previousState = WindowState;
                previous = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                WindowState = FormWindowState.Normal;
                Size = new Size(600, 450);
            } else { Bounds = previous; WindowState = previousState; }
            small = !small;
            compact.Text = small ? "\uE923" : "\uE8A7";
            compact.AccessibleName = small ? "恢复窗口" : "小窗";
            toolbarTips.SetToolTip(compact, compact.AccessibleName);
            ApplyCompact();
        }
        async void ApplyCompact() {
            try {
                if (closing || web?.CoreWebView2 == null || !Campus.IsCampus(web.CoreWebView2.Source)) return;
                await web.CoreWebView2.ExecuteScriptAsync(
                "document.documentElement.classList.toggle('desktop-compact'," + (small ? "true" : "false") + ")");
            }
            catch (InvalidOperationException) { /* Window closed or navigation replaced the page. */ }
            catch (COMException) { /* Renderer exited during script execution. */ }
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
