using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

namespace Chordior.Deployment
{
    public sealed class ManagerWindow : Window
    {
        private const string InstallIcon = "M12 3 V15 M6.5 9.5 L12 15 17.5 9.5 M4 15 V19 Q4 21 6 21 H18 Q20 21 20 19 V15";
        private const string UpdateIcon = "M12 17 V3 M6 9 L12 3 18 9 M4 16 V19 Q4 21 6 21 H18 Q20 21 20 19 V16";
        private const string RepairIcon = "M15 4 A6 6 0 0 0 7.8 11.7 L2.9 16.6 A2.8 2.8 0 0 0 7 20.5 L12 15.5 A6 6 0 0 0 20.1 8 L16.5 11.3 12.5 10.5 11.7 6.7 Z";
        private const string DeleteIcon = "M4 6 H20 M9 6 V3 H15 V6 M6 6 L7.2 19 Q7.3 21 9.3 21 H14.7 Q16.7 21 16.8 19 L18 6 M10 10 V17 M14 10 V17";
        private const string CloseIcon = "M5 5 L19 19 M19 5 L5 19";
        private const string CheckIcon = "M4 12 L9 17 20 6";
        private const string FolderIcon = "M3 18 V6 Q3 4 5 4 H10 L13 7 H19 Q21 7 21 9 V18 Q21 20 19 20 H5 Q3 20 3 18 Z M3 10 H21";
        private const string RefreshIcon = "M20 10 A8.3 8.3 0 0 0 5 7 L3 10 M3 4 V10 H9 M4 14 A8.3 8.3 0 0 0 19 17 L21 14 M21 20 V14 H15";
        private const string MachineIcon = "M3 5 Q3 3 5 3 H19 Q21 3 21 5 V15 Q21 17 19 17 H5 Q3 17 3 15 Z M12 17 V21 M8 21 H16";
        private const string UserIcon = "M16 7 A4 4 0 1 1 8 7 A4 4 0 1 1 16 7 M4 21 V19 C4 12 20 12 20 19 V21";
        private static readonly Brush White = Ink("#F1F6F4");
        private static readonly Brush Mint = Ink("#8CE8CD");
        private static readonly Brush Muted = Ink("#A3BBBE");
        private static readonly Brush Alert = Ink("#FFAAA3");
        private static readonly Brush Amber = Ink("#F7CC95");
        private static readonly Brush Line = Ink("#2ED6EDEE");

        private readonly DeploymentEngine engine;
        private readonly Grid sheet = new Grid();
        private readonly TextBlock title, description, version, installed, scope, path;
        private readonly Border meter = new Border { CornerRadius = new CornerRadius(2), Background = Mint };
        private readonly Border track = new Border { Height = 3, Background = Line, CornerRadius = new CornerRadius(2) };
        private readonly IconButton apply, remove, cancel, open, close, refresh, machine, account;
        private readonly WaveMark mark = new WaveMark();
        private InstallStatus state;
        private bool working, confirming;
        private int lastProgress;
        private string action;

        public ManagerWindow(DeploymentEngine engine)
        {
            if (engine == null) throw new ArgumentNullException("engine");
            this.engine = engine;
            Title = "Chordior Monitor · VST3 安装与管理";
            using (Stream stream = typeof(ManagerWindow).Assembly.GetManifestResourceStream("Icon.ico"))
                Icon = BitmapFrame.Create(stream, BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
            Width = 590;
            Height = 370;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            WindowStyle = WindowStyle.None;
            ResizeMode = ResizeMode.NoResize;
            AllowsTransparency = true;
            Background = Brushes.Transparent;
            FontFamily = new FontFamily("Segoe UI, Microsoft YaHei UI");
            Foreground = White;
            UseLayoutRounding = true;
            TextOptions.SetTextFormattingMode(this, TextFormattingMode.Display);
            var material = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, .93) };
            material.GradientStops.Add(new GradientStop(ColorOf("#244B4D"), 0));
            material.GradientStops.Add(new GradientStop(ColorOf("#182D34"), .49));
            material.GradientStops.Add(new GradientStop(ColorOf("#111F28"), 1));
            Content = new Border
            {
                Child = sheet, Background = material, BorderBrush = Ink("#53758B8A"),
                BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(17)
            };
            sheet.Margin = new Thickness(28, 0, 28, 0);
            foreach (double h in new[] { 68d, 117d, 5d, 88d, 90d })
                sheet.RowDefinitions.Add(new RowDefinition { Height = new GridLength(h) });

            var header = new Grid();
            Put(sheet, header, 0);
            var brand = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            brand.Children.Add(new BrandMark());
            var product = Text("Chordior", 22, White, true);
            product.Margin = new Thickness(10, 0, 0, 1);
            brand.Children.Add(product);
            var edition = Text("Monitor", 22, Muted, false);
            edition.Margin = new Thickness(6, 0, 0, 1);
            brand.Children.Add(edition);
            header.Children.Add(brand);
            close = CreateButton(CloseIcon, "关闭", 34, delegate { Close(); });
            close.HorizontalAlignment = HorizontalAlignment.Right;
            close.Margin = new Thickness(0, 0, -10, 0);
            header.Children.Add(close);

            var hero = new Grid();
            Put(sheet, hero, 1);
            hero.ColumnDefinitions.Add(new ColumnDefinition());
            hero.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(140) });
            var copy = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            title = Text("", 25, White, true);
            title.TextTrimming = TextTrimming.CharacterEllipsis;
            description = Text("", 13, Muted, false);
            description.Margin = new Thickness(0, 7, 6, 0);
            description.MaxHeight = 43;
            description.LineHeight = 20;
            description.TextWrapping = TextWrapping.Wrap;
            description.TextTrimming = TextTrimming.CharacterEllipsis;
            copy.Children.Add(title);
            copy.Children.Add(description);
            hero.Children.Add(copy);
            Grid.SetColumn(mark, 1);
            hero.Children.Add(mark);

            Put(sheet, track, 2);
            Put(sheet, meter, 2);
            meter.HorizontalAlignment = HorizontalAlignment.Left;
            meter.Width = 0;
            meter.Height = 3;

            var location = new Grid();
            Put(sheet, location, 3);
            var pathGroup = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 129, 0) };
            scope = Text("", 12, Muted, false);
            pathGroup.Children.Add(scope);
            path = Text("", 14, White, false);
            path.TextTrimming = TextTrimming.CharacterEllipsis;
            path.Margin = new Thickness(0, 5, 0, 0);
            pathGroup.Children.Add(path);
            location.Children.Add(pathGroup);
            var targets = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
            machine = CreateButton(MachineIcon, "公共 VST3 目录（所有用户）", 36, delegate { Choose(true); });
            account = CreateButton(UserIcon, "当前用户的 VST3 目录", 36, delegate { Choose(false); });
            open = CreateButton(FolderIcon, "打开插件所在目录", 34, OpenFolder);
            open.Margin = new Thickness(9, 0, 0, 0);
            targets.Children.Add(machine);
            targets.Children.Add(account);
            targets.Children.Add(open);
            location.Children.Add(targets);

            var footer = new Grid { Margin = new Thickness(0, 0, 0, 15) };
            Put(sheet, footer, 4);
            var packages = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 191, 0) };
            version = Text("VST3 乐器    /    Windows x64    /    v" + engine.Version, 13, White, true);
            installed = Text("", 12, Muted, false);
            installed.Margin = new Thickness(0, 4, 0, 0);
            installed.TextTrimming = TextTrimming.CharacterEllipsis;
            packages.Children.Add(version);
            packages.Children.Add(installed);
            footer.Children.Add(packages);
            var actions = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
            refresh = CreateButton(RefreshIcon, "重新检测", 36, delegate { ReadStatus(); });
            cancel = CreateButton(CloseIcon, "取消卸载", 42, CancelRemoval);
            remove = CreateButton(DeleteIcon, "卸载插件", 42, ConfirmRemoval);
            remove.Danger = true;
            apply = CreateButton(InstallIcon, "安装插件", 54, delegate { Run(false); });
            apply.Primary = true;
            foreach (IconButton item in new[] { refresh, cancel, remove, apply })
            {
                item.Margin = new Thickness(9, 0, 0, 0);
                actions.Children.Add(item);
            }
            footer.Children.Add(actions);
            ReadStatus();
            Loaded += delegate { FocusAction(); };
            Activated += delegate { if (!working && !confirming && state != null && state.Busy) ReadStatus(); };
            PreviewKeyDown += Escape;
            Closing += PreventBusyClose;
            MouseLeftButtonDown += delegate(object sender, MouseButtonEventArgs e)
            {
                if (!e.Handled && e.LeftButton == MouseButtonState.Pressed) DragMove();
            };
        }

        private static Color ColorOf(string value) { return (Color)ColorConverter.ConvertFromString(value); }
        private static Brush Ink(string value)
        {
            var brush = new SolidColorBrush(ColorOf(value));
            brush.Freeze();
            return brush;
        }
        private static void Put(Grid parent, FrameworkElement child, int row)
        {
            Grid.SetRow(child, row);
            parent.Children.Add(child);
        }
        private static TextBlock Text(string value, double size, Brush tone, bool bold)
        {
            return new TextBlock { Text = value, FontSize = size, Foreground = tone,
                FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal, VerticalAlignment = VerticalAlignment.Center };
        }
        private static IconButton CreateButton(string shape, string name, double size, Action clicked)
        {
            var button = new IconButton(size);
            button.SetIcon(shape, name);
            button.Click += delegate { clicked(); };
            return button;
        }

        private void Message(string heading, string detail, Brush color)
        {
            title.Text = heading;
            title.Foreground = color;
            description.Text = detail ?? "";
            description.ToolTip = description.Text;
            mark.Tone = color;
            mark.InvalidateVisual();
            AutomationProperties.SetName(title, heading + "，" + description.Text);
        }

        private void FocusAction()
        {
            if (confirming) cancel.Focus();
            else if (apply.IsEnabled) apply.Focus();
            else refresh.Focus();
        }

        private void Controls()
        {
            bool manageable = !working && state != null && state.CanManage && !state.Busy;
            bool hasPlugin = state != null && state.Installed;
            apply.IsEnabled = manageable && !state.IsNewer && !state.HasOtherCopy;
            remove.IsEnabled = manageable && hasPlugin;
            open.IsEnabled = !working && !confirming && Directory.Exists(Path.GetDirectoryName(engine.Destination));
            machine.IsEnabled = account.IsEnabled = !working && !confirming && engine.CanSwitch;
            account.Visibility = machine.Visibility = engine.CanSwitch ? Visibility.Visible : Visibility.Collapsed;
            machine.Primary = engine.IsShared;
            account.Primary = !engine.IsShared;
            machine.InvalidateVisual();
            account.InvalidateVisual();
            refresh.IsEnabled = close.IsEnabled = !working;
            cancel.Visibility = confirming ? Visibility.Visible : Visibility.Collapsed;
            refresh.Visibility = apply.Visibility = confirming ? Visibility.Collapsed : Visibility.Visible;
            remove.Visibility = hasPlugin ? Visibility.Visible : Visibility.Collapsed;
            remove.Primary = confirming;
            remove.SetIcon(confirming ? CheckIcon : DeleteIcon, confirming ? "确认卸载插件" : "卸载插件");
        }

        private void ReadStatus()
        {
            confirming = false;
            try
            {
                scope.Text = engine.IsShared ? "公共 VST3 目录  ·  所有用户" : "VST3 目录  ·  当前用户";
                string folder = Path.GetDirectoryName(engine.Destination);
                string user = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (!String.IsNullOrEmpty(user) && folder.StartsWith(user + "\\", StringComparison.OrdinalIgnoreCase))
                    folder = "%LOCALAPPDATA%" + folder.Substring(user.Length);
                path.Text = folder;
                path.ToolTip = engine.Destination;
                state = engine.GetStatus();
                bool installedNow = state.Installed;
                action = !installedNow ? "安装" : state.SameVersion ? "修复" : "更新";
                string symbol = !installedNow ? InstallIcon : state.SameVersion ? RepairIcon : UpdateIcon;
                apply.SetIcon(symbol, state.IsNewer ? "已安装更新版本" : action + "插件");
                installed.Text = installedNow ? "已安装    v" + state.CurrentVersion : "此目录未安装";
                string heading = state.Busy ? "插件正在使用" : state.HasOtherCopy ?
                    (installedNow ? "存在多个副本" : "已在其他目录安装") : !state.CanManage ? "暂时无法管理"
                    : state.IsNewer ? "已安装更新版本" : !installedNow ? "准备安装"
                    : state.SameVersion ? "已是当前版本" : "有可用更新";
                string detail = state.Message;
                if (String.IsNullOrWhiteSpace(detail))
                    detail = state.Busy ? "请先关闭正在使用插件的宿主，再重新检测。"
                        : state.IsNewer ? "此安装包的版本较低，已停用更新。"
                        : state.SameVersion ? "可修复缺失或受损的插件文件。"
                        : "在宿主的 VST 乐器列表中加载 Chordior Monitor。";
                if (engine.NeedsElevation && state.CanManage && !state.HasOtherCopy && !state.IsNewer)
                    detail = "获得管理员权限后，请在新窗口确认操作。";
                else if (engine.SharedOnly && state.CanManage && !state.HasOtherCopy && !state.IsNewer)
                    detail = "已获得管理员权限。请确认对公共目录的操作。";
                bool retiringInsert = state.HasLegacyInsert && state.CanManage && !state.HasOtherCopy && !state.IsNewer;
                if (retiringInsert)
                    detail = "更新将移除 Chordior Monitor FX。\n仍使用该插入效果的旧工程会提示插件缺失。";
                Message(heading, detail, state.Busy || !state.CanManage || state.HasOtherCopy || retiringInsert ? Amber : White);
                meter.Width = 0;
            }
            catch (Exception ex)
            {
                state = null;
                installed.Text = "未能读取安装状态";
                Message("检测失败", ex.Message, Alert);
            }
            Controls();
        }

        private void Choose(bool shared)
        {
            if (!engine.CanSwitch || working || confirming || shared == engine.IsShared) return;
            engine.ToggleLocation();
            ReadStatus();
        }

        private void OpenFolder()
        {
            try
            {
                var parent = Path.GetDirectoryName(engine.Destination.TrimEnd(Path.DirectorySeparatorChar));
                if (!Directory.Exists(parent)) { ReadStatus(); return; }
                Process.Start(new ProcessStartInfo(parent) { UseShellExecute = true });
            }
            catch (Exception ex) { Message("无法打开目录", ex.Message, Alert); }
        }

        private void ConfirmRemoval()
        {
            if (confirming) { Run(true); return; }
            confirming = true;
            Message("确认卸载 Chordior Monitor？", engine.IsShared
                ? "移除公共目录中的插件，将影响这台电脑上的所有用户。"
                : "仅移除当前用户的插件，保留宿主工程和其他乐器。", Alert);
            Controls();
            cancel.Focus();
        }

        private void CancelRemoval() { ReadStatus(); FocusAction(); }

        private async void Run(bool uninstall)
        {
            if (working || state == null || !state.CanManage || state.Busy ||
                (uninstall ? !confirming || !state.Installed : state.IsNewer || state.HasOtherCopy)) return;
            if (engine.NeedsElevation)
            {
                // Only open a fresh interactive manager. No paths, files or
                // destructive operations are accepted on the command line.
                try
                {
                    var start = new ProcessStartInfo(typeof(ManagerWindow).Assembly.Location, "--shared")
                    {
                        Verb = "runas", UseShellExecute = true,
                        WorkingDirectory = Environment.SystemDirectory
                    };
                    using (var elevated = Process.Start(start))
                        if (elevated != null) Close();
                }
                catch (Win32Exception ex)
                {
                    ReadStatus();
                    Message(ex.NativeErrorCode == 1223 ? "已取消授权" : "无法打开管理员窗口",
                        ex.NativeErrorCode == 1223 ? "插件文件未更改。" : ex.Message, Amber);
                }
                return;
            }
            string verb = uninstall ? "卸载" : action;
            working = true;
            confirming = false;
            lastProgress = 0;
            Controls();
            Message("正在" + verb, "0%", Mint);
            meter.Width = 0;
            try
            {
                var progress = new Progress<int>(delegate(int amount)
                {
                    if (!working) return;
                    lastProgress = Math.Max(lastProgress, Math.Min(100, amount));
                    meter.Width = track.ActualWidth * lastProgress / 100.0;
                    description.Text = lastProgress + "%";
                    description.ToolTip = null;
                });
                Action<int> report = ((IProgress<int>)progress).Report;
                await Task.Run(delegate
                {
                    if (uninstall) engine.Uninstall(report);
                    else engine.Install(report);
                });
                working = false;
                ReadStatus();
                if (state != null && state.Installed != uninstall)
                {
                    meter.Width = track.ActualWidth;
                    Message(verb + "完成", uninstall ? "请在宿主中重新扫描 VST3。"
                        : "在 Cubase 16 中重新扫描 VST3。\n在乐器堆栈中添加 Chordior Monitor。", Mint);
                }
            }
            catch (Exception ex)
            {
                working = false;
                ReadStatus();
                Message(verb + "失败", ex.Message, Alert);
            }
            finally { working = false; Controls(); FocusAction(); }
        }

        private void Escape(object sender, KeyEventArgs e)
        {
            if (e.Key != Key.Escape) return;
            e.Handled = true;
            if (working) return;
            if (confirming) CancelRemoval();
            else Close();
        }
        private void PreventBusyClose(object sender, CancelEventArgs args) { args.Cancel = working; }

#if PREVIEW
        public void RenderForTest(string path)
        {
            var root = (FrameworkElement)Content;
            var size = new Size(Width, Height);
            root.Measure(size);
            root.Arrange(new Rect(size));
            root.UpdateLayout();
            var image = new RenderTargetBitmap((int)Width, (int)Height, 96, 96, PixelFormats.Pbgra32);
            image.Render(root);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(image));
            using (Stream stream = File.Create(path)) encoder.Save(stream);
        }
#endif

        private sealed class BrandMark : FrameworkElement
        {
            public BrandMark() { Width = 27; Height = 30; }
            protected override void OnRender(DrawingContext dc)
            {
                var pen = new Pen(Mint, 3.4) { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
                for (int i = 0; i < 5; i++)
                {
                    double x = 2.5 + 5.5 * i, half = new[] { 2d, 7d, 11d, 7d, 2d }[i];
                    dc.DrawLine(pen, new Point(x, 15 - half), new Point(x, 15 + half));
                }
            }
        }

        private sealed class WaveMark : FrameworkElement
        {
            public Brush Tone = Mint;
            protected override void OnRender(DrawingContext dc)
            {
                var color = Tone == White ? Mint : Tone;
                double mid = ActualHeight * .5;
                for (int i = 0; i < 29; i++)
                {
                    double x = i * 4.9 + 1;
                    double h = 1.4 + Math.Pow(Math.Sin(Math.PI * i / 28), 1.15) *
                        (5 + 20 * Math.Pow(.5 + .5 * Math.Cos((i - 14) * 1.29), 1.6));
                    dc.PushOpacity(.21 + .75 * Math.Sin(Math.PI * i / 28));
                    dc.DrawRoundedRectangle(color, null, new Rect(x, mid - h, 2.4, 2 * h), 1.2, 1.2);
                    dc.Pop();
                }
            }
        }

        private sealed class IconButton : Button
        {
            private Geometry icon;
            public bool Danger, Primary;
            private static readonly DependencyProperty LightProperty =
                DependencyProperty.Register("Light", typeof(double), typeof(IconButton),
                    new FrameworkPropertyMetadata(0d, FrameworkPropertyMetadataOptions.AffectsRender));

            public IconButton(double size)
            {
                Width = Height = size;
                Cursor = Cursors.Hand;
                Background = Brushes.Transparent;
                VerticalAlignment = VerticalAlignment.Center;
                FocusVisualStyle = null;
                Template = new ControlTemplate(typeof(Button))
                    { VisualTree = new FrameworkElementFactory(typeof(Border)) };
                ToolTipService.SetInitialShowDelay(this, 250);
                ToolTipService.SetShowOnDisabled(this, true);
                MouseEnter += delegate { Glow(1); };
                MouseLeave += delegate { Glow(0); };
                IsKeyboardFocusedChanged += delegate { InvalidateVisual(); };
                IsEnabledChanged += delegate { InvalidateVisual(); };
            }

            private void Glow(double value)
            {
                BeginAnimation(LightProperty, new DoubleAnimation(value, TimeSpan.FromMilliseconds(
                    SystemParameters.ClientAreaAnimation ? 110 : 0)));
            }
            public void SetIcon(string data, string name)
            {
                icon = Geometry.Parse(data);
                icon.Freeze();
                ToolTip = name;
                AutomationProperties.SetName(this, name);
                AutomationProperties.SetHelpText(this, name);
                InvalidateVisual();
            }
            protected override void OnRender(DrawingContext dc)
            {
                double size = ActualWidth;
                double mid = size / 2;
                if (size < 5 || icon == null) return;
                double k = Primary ? 1 : .79;
                var accent = Danger ? Alert : Mint;
                var rectangle = new Rect(2, 2, size - 4, size - 4);
                dc.PushOpacity(IsEnabled ? 1 : .32);
                dc.DrawRoundedRectangle(Primary ? accent : Brushes.Transparent, null, rectangle, 12, 12);
                dc.PushOpacity((double)GetValue(LightProperty) * (Primary ? .19 : .12));
                dc.DrawRoundedRectangle(Primary ? Brushes.White : Danger ? Alert : Mint, null, rectangle, 12, 12);
                dc.Pop();
                if (IsKeyboardFocused)
                    dc.DrawRoundedRectangle(null, new Pen(Amber, 1.5), new Rect(.8, .8, size - 1.6, size - 1.6), 13, 13);
                dc.PushTransform(new TranslateTransform(mid, mid + (IsPressed ? 1 : 0)));
                dc.PushTransform(new ScaleTransform(k, k));
                dc.PushTransform(new TranslateTransform(-12, -12));
                var pen = new Pen(Primary ? Ink("#0E3533") : Danger ? Alert : White, 1.95)
                    { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round, LineJoin = PenLineJoin.Round };
                dc.DrawGeometry(null, pen, icon);
                dc.Pop(); dc.Pop(); dc.Pop(); dc.Pop();
            }
        }
    }
}
