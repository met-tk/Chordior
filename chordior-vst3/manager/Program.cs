using System;
using System.Reflection;
using System.Windows;

[assembly: AssemblyTitle("Chordior Monitor VST3 Setup")]
[assembly: AssemblyDescription("Chordior Monitor · Windows VST3 插件管理器")]
[assembly: AssemblyProduct("Chordior Monitor")]
[assembly: AssemblyCompany("Chordior")]

namespace Chordior.Deployment
{
    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length > 1 || (args.Length == 1 && args[0] != "--shared")) return 2;
            var app = new Application();
            var window = new ManagerWindow(new DeploymentEngine(args.Length == 1));
            return app.Run(window);
        }
    }
}
