using System;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using System.Threading.Tasks;

namespace Chordior.Deployment
{
    static class Preview
    {
        static T Find<T>(DependencyObject node, string label) where T : FrameworkElement
        {
            T value = node as T;
            if (value != null && (AutomationProperties.GetName(value) == label ||
                (node is TextBlock && ((TextBlock)node).Text == label))) return value;
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(node); ++i)
            {
                var result = Find<T>(VisualTreeHelper.GetChild(node, i), label);
                if (result != null) return result;
            }
            return null;
        }

        static void Click(FrameworkElement sheet, string name)
        {
            Button button = Find<Button>(sheet, name);
            if (button == null || !button.IsEnabled || button.Visibility != Visibility.Visible)
                throw new InvalidOperationException(name);
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }

        static async Task Expect(FrameworkElement sheet, string state)
        {
            for (int i = 0; i < 300; ++i)
            {
                if (Find<TextBlock>(sheet, state) != null) return;
                await Task.Delay(50);
            }
            throw new TimeoutException(state);
        }

        static async Task TestWindow(string folder)
        {
            var root = Path.Combine(Path.GetFullPath(folder), Guid.NewGuid().ToString("N"));
            var engine = new DeploymentEngine(root, Path.Combine(folder, Guid.NewGuid().ToString("N")));
            var window = new ManagerWindow(engine);
            var sheet = (FrameworkElement)window.Content;
            window.RenderForTest(Path.Combine(folder, "before-install.png"));
            if (!engine.IsShared) throw new InvalidOperationException("Default scope");
            Click(sheet, "当前用户的 VST3 目录");
            if (engine.IsShared) throw new InvalidOperationException("User scope");
            Click(sheet, "公共 VST3 目录（所有用户）");
            if (!engine.IsShared) throw new InvalidOperationException("Shared scope");
            Click(sheet, "安装插件");
            await Expect(sheet, "安装完成");
            window.RenderForTest(Path.Combine(folder, "installed.png"));
            Click(sheet, "卸载插件");
            window.RenderForTest(Path.Combine(folder, "uninstall.png"));
            Click(sheet, "取消卸载");
            if (!engine.GetStatus().Installed) throw new InvalidOperationException("Cancel");
            Click(sheet, "卸载插件");
            Click(sheet, "确认卸载插件");
            await Expect(sheet, "卸载完成");
            if (Directory.Exists(engine.Destination)) throw new InvalidOperationException("Remove");
            Console.WriteLine("WPF install, confirmation, cancel and uninstall passed in temporary profile");
        }

        [STAThread]
        static int Main(string[] args)
        {
            var app = new Application();
            var engine = new DeploymentEngine();
            var status = engine.GetStatus();
            Console.WriteLine("Installed={0} Manageable={1} {2} {3}",
                status.Installed, status.CanManage, engine.Destination, status.Message);
            var preview = new ManagerWindow(engine);
            preview.RenderForTest(Path.Combine(args[0], "manager.png"));
            engine.ToggleLocation();
            var alternative = new ManagerWindow(engine);
            alternative.RenderForTest(Path.Combine(args[0], "alternative.png"));
            app.ShutdownMode = ShutdownMode.OnExplicitShutdown;
            app.Dispatcher.BeginInvoke(new Action(async delegate
            {
                try { await TestWindow(args[0]); app.Shutdown(0); }
                catch (Exception ex) { Console.Error.WriteLine(ex); app.Shutdown(1); }
            }));
            return app.Run();
        }
    }
}
