using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Runtime.InteropServices;

namespace Chordior.Deployment
{
    // Console test target. Always pass an existing, disposable project test
    // directory. There is deliberately no default installation location.
    internal static class ManagerTests
    {
        private static readonly Action<int> Ignore = delegate(int value) { };
        private const string Sentinel = "Keep this user-owned file intact.";
        private const string InstrumentId = "49E71FB2BB7640C6BC88A245A210BE72";
        private const string EffectId = "6BC54C9175304038A32E32AF94361D39";
        // A build from a clean checkout does not require a prior release ZIP.
        private const string LegacyInfo =
            "{\"Name\":\"Chordior Monitor\",\"Version\":\"1.0.0\"," +
            "\"Factory Info\":{\"Vendor\":\"Chordior\"},\"Classes\":[{" +
            "\"CID\":\"" + InstrumentId + "\",\"Category\":\"Audio Module Class\"," +
            "\"Name\":\"Chordior Monitor\",\"Vendor\":\"Chordior\",\"Version\":\"1.0.0\"," +
            "\"Sub Categories\":[\"Instrument\",\"Tools\",],},],}";

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr LoadLibrary(string library);
        [DllImport("kernel32.dll")]
        static extern bool FreeLibrary(IntPtr library);

        private static void Check(bool condition, string detail)
        {
            if (!condition) throw new Exception(detail);
        }

        private static void Denied(Action operation, string detail)
        {
            try
            {
                operation();
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException ||
                      ex is InvalidOperationException || ex is InvalidDataException ||
                      ex is NotSupportedException || ex is System.Security.SecurityException))
                    throw;
                Console.WriteLine("Blocked {0} ({1})", detail, ex.GetType().Name);
                return;
            }
            throw new Exception("Unexpected success: " + detail);
        }

        private static string Digest(string path)
        {
            using (var input = File.OpenRead(path))
            using (var sha = SHA256.Create())
                return Convert.ToBase64String(sha.ComputeHash(input));
        }

        private static void CheckCurrent(DeploymentEngine engine)
        {
            var status = engine.GetStatus();
            Check(status.Installed && status.CanManage && !status.Busy &&
                  status.SameVersion && !status.IsNewer && status.CurrentVersion == engine.Version,
                  "Expected a manageable current version. " + status.Message);
        }

        private static void CheckUserFile(string path)
        {
            Check(File.Exists(path) && File.ReadAllText(path) == Sentinel,
                  "File outside the managed payload was changed: " + path);
        }

        private static void Exercise(string root)
        {
            var engine = new DeploymentEngine(root);
            var vst = Path.Combine(root, "VST3");
            var bundle = Path.Combine(vst, "Chordior Monitor.vst3");
            Check(String.Equals(Path.GetFullPath(engine.Destination).TrimEnd('\\'), bundle,
                                StringComparison.OrdinalIgnoreCase),
                  "Test destination does not match the injected sandbox. Aborting.");
            Check(!Directory.Exists(bundle) && !File.Exists(bundle), "Expected a fresh sandbox");
            var contents = Path.Combine(bundle, "Contents");
            var resources = Path.Combine(contents, "Resources");
            var marker = Path.Combine(resources, "ChordiorMonitor.files");
            var module = Path.Combine(resources, "moduleinfo.json");
            var editor = Path.Combine(resources, "ChordiorView", "ChordiorView.exe");
            var plugin = Path.Combine(contents, "x86_64-win", "Chordior Monitor.vst3");
            var neighbor = Path.Combine(vst, "Another Instrument.vst3");
            Directory.CreateDirectory(vst);
            File.WriteAllText(neighbor, Sentinel);

            var empty = engine.GetStatus();
            Check(!empty.Installed && empty.CanManage && !empty.Busy,
                  "Fresh sandbox is not installable. " + empty.Message);
            int reported = -1;
            engine.Install(delegate(int percent)
            {
                Check(percent >= 0 && percent <= 100 && percent >= reported,
                      "Invalid or decreasing installation progress");
                reported = percent;
            });
            Check(reported == 100, "First installation did not report completion");
            CheckCurrent(engine);
            Check(File.Exists(marker) && File.Exists(module) && File.Exists(editor) && File.Exists(plugin),
                  "Missing component of the installed bundle");
            string editorDigest = Digest(editor), pluginDigest = Digest(plugin);
            string moduleDigest = Digest(module);
            string current = File.ReadAllText(module);
            string token = "\"" + engine.Version + "\"";
            var snapshots = Path.Combine(resources, "Snapshots");
            Check(current.Contains(token) && current.Contains(InstrumentId) && !current.Contains(EffectId) &&
                  !current.Contains("\"Chordior Monitor FX\"") && !engine.GetStatus().HasLegacyInsert &&
                  Directory.GetFiles(snapshots).Length == 1 &&
                  File.Exists(Path.Combine(snapshots, InstrumentId + "_snapshot_1.5x.png")),
                  "Expected only the original instrument and its snapshot");
            var utf8 = new UTF8Encoding(false);
            CheckUserFile(neighbor);
            Console.WriteLine("Initial install v{0} OK", engine.Version);

            // Model the original single-instrument installation with a 1.0 receipt.
            File.WriteAllText(module, LegacyInfo, utf8);
            string[] inventory = File.ReadAllLines(marker);
            Check(inventory[0] == InstrumentId, "Receipt no longer identifies the original bundle");
            inventory[1] = "1.0.0";
            File.WriteAllLines(marker, inventory, utf8);
            var prior = engine.GetStatus();
            Check(prior.Installed && prior.CanManage && !prior.SameVersion && !prior.IsNewer &&
                  prior.CurrentVersion == "1.0.0", "Failed to detect the installed instrument-only release");
            engine.Install(Ignore);
            CheckCurrent(engine);
            Check(Digest(module) == moduleDigest && File.ReadAllLines(marker)[1] == engine.Version,
                  "Managed upgrade did not restore the instrument and update the receipt");
            CheckUserFile(neighbor);
            Console.WriteLine("Original 1.0.0 instrument upgrade OK");

            File.Delete(editor);
            CheckCurrent(engine);
            engine.Install(Ignore);
            CheckCurrent(engine);
            Check(Digest(editor) == editorDigest && Digest(plugin) == pluginDigest,
                  "Same-version repair did not restore the complete editor");
            Console.WriteLine("Same-version repair OK");

            using (File.Open(plugin, FileMode.Open, FileAccess.Read, FileShare.None))
            {
                Check(engine.GetStatus().Busy, "An exclusively locked VST3 was reported as idle");
                Denied(delegate { engine.Install(Ignore); }, "repair while DLL is locked");
                Denied(delegate { engine.Uninstall(Ignore); }, "removal while DLL is locked");
                Check(File.Exists(plugin) && File.Exists(marker) && Digest(editor) == editorDigest,
                      "Busy check changed the installed bundle");
            }
            CheckCurrent(engine);
            Check(Digest(plugin) == pluginDigest, "Locked VST3 changed");
            // A host can keep the DLL mapped even with the editor closed.
            var loaded = LoadLibrary(plugin);
            Check(loaded != IntPtr.Zero, "Verified module could not be loaded");
            try
            {
                Check(engine.GetStatus().Busy, "Loaded VST3 image was reported as idle");
                Denied(delegate { engine.Uninstall(Ignore); }, "removal of a loaded plug-in");
            }
            finally { FreeLibrary(loaded); }
            CheckCurrent(engine);

            // A manually copied distribution has no manager inventory. Test
            // both identical and lower versions with a genuine module identity.
            File.Delete(marker);
            CheckCurrent(engine);
            var retired = Path.Combine(snapshots, EffectId + "_snapshot_1.5x.png");
            File.WriteAllText(module, LegacyInfo.Replace("1.0.0", "1.4.0").Replace("},],}",
                "},{\"CID\":\"" + EffectId + "\",\"Name\":\"Chordior Monitor FX\"},],}"), utf8);
            File.WriteAllText(retired, Sentinel);
            Check(engine.GetStatus().HasLegacyInsert, "Previous insert was not detected");
            Denied(delegate { engine.Install(Ignore); }, "modified insert preview during update");
            Denied(delegate { engine.Uninstall(Ignore); }, "modified insert preview during removal");
            CheckUserFile(retired);
            File.Delete(retired);
            File.WriteAllText(module, current, utf8);
            CheckCurrent(engine);
            // The empty English .qm file in 1.0.0 consists of Qt's 16-byte magic.
            var translation = Path.Combine(resources, @"ChordiorView\PyQt5\Qt5\translations\qt_en.qm");
            var original = Convert.FromBase64String("PLhkGMrvnJXNIRy/YKG93Q==");
            Directory.CreateDirectory(Path.GetDirectoryName(translation));
            File.WriteAllBytes(translation, original);
            Denied(delegate { engine.Install(Ignore); }, "legacy file in a newer manual installation");
            File.WriteAllText(module, LegacyInfo, utf8);
            File.WriteAllText(translation, Sentinel);
            Denied(delegate { engine.Install(Ignore); }, "modified legacy translation during update");
            Denied(delegate { engine.Uninstall(Ignore); }, "modified legacy translation during removal");
            CheckUserFile(translation);
            File.WriteAllBytes(translation, original);
            string other = translation + ".backup";
            File.WriteAllBytes(other, original);
            Denied(delegate { engine.Install(Ignore); }, "legacy content at an unrecognized path");
            Check(File.Exists(other), "Backup removed during blocked upgrade");
            File.Delete(other);
            var old = engine.GetStatus();
            Check(old.Installed && old.CanManage && !old.Busy && !old.SameVersion && !old.IsNewer &&
                  old.CurrentVersion == "1.0.0", "Manual older copy was not detected. " + old.Message);
            engine.Install(Ignore);
            CheckCurrent(engine);
            Check(File.Exists(marker) && !File.Exists(translation) &&
                  Digest(module) == moduleDigest && Digest(editor) == editorDigest,
                  "Updating a manual copy did not restore version or inventory");
            Console.WriteLine("Manual copy recognition and update OK");

            File.Delete(marker);
            File.WriteAllText(module, current.Replace(token, "\"99.0.0\""), utf8);
            string newerDigest = Digest(module);
            var newer = engine.GetStatus();
            Check(newer.Installed && newer.IsNewer && !newer.SameVersion &&
                  newer.CurrentVersion == "99.0.0", "Downgrade was not flagged. " + newer.Message);
            Denied(delegate { engine.Install(Ignore); }, "downgrade");
            Check(Digest(module) == newerDigest && Digest(plugin) == pluginDigest && !File.Exists(marker),
                  "Downgrade attempt changed the newer installation");
            File.WriteAllText(module, current, utf8);
            engine.Install(Ignore);
            CheckCurrent(engine);

            var extra = Path.Combine(resources, "ChordiorView", "personal-notes.txt");
            File.WriteAllText(extra, Sentinel);
            Denied(delegate { engine.Uninstall(Ignore); }, "removal with an unknown user file");
            CheckUserFile(extra);
            Denied(delegate { engine.Install(Ignore); }, "replacement with an unknown user file");
            CheckUserFile(extra);
            Check(Digest(plugin) == pluginDigest && Digest(editor) == editorDigest,
                  "User-file protection changed installed components");
            File.Delete(extra);
            CheckCurrent(engine);
            // Exercise rollback after moving the existing bundle into staging.
            bool injected = false;
            Denied(delegate
            {
                engine.Uninstall(delegate(int percent)
                {
                    if (percent < 100 && !Directory.Exists(bundle))
                    {
                        injected = true;
                        throw new IOException("Simulated interruption during removal");
                    }
                });
            }, "interrupted transaction");
            Check(injected && Digest(plugin) == pluginDigest && Digest(editor) == editorDigest &&
                  Digest(module) == moduleDigest, "Interruption did not restore the installation");
            CheckCurrent(engine);
            CheckUserFile(neighbor);
            engine.Uninstall(Ignore);
            Check(!Directory.Exists(bundle) && !engine.GetStatus().Installed,
                  "Uninstall left the managed bundle in place");
            CheckUserFile(neighbor);
            Console.WriteLine("Uninstall preserved adjacent files");

            // Even a matching directory and binary name are not ownership.
            Directory.CreateDirectory(Path.GetDirectoryName(plugin));
            Directory.CreateDirectory(resources);
            File.WriteAllText(plugin, Sentinel);
            File.WriteAllText(module, "{\"Name\":\"Someone Else\",\"Version\":\"0.9.0\"}", utf8);
            string foreignDigest = Digest(module);
            Check(!engine.GetStatus().CanManage, "Foreign bundle was reported as manageable");
            Denied(delegate { engine.Uninstall(Ignore); }, "removal of a foreign bundle");
            Denied(delegate { engine.Install(Ignore); }, "replacement of a foreign bundle");
            CheckUserFile(plugin);
            CheckUserFile(neighbor);
            Check(Digest(module) == foreignDigest, "Unrecognized metadata changed");
            Console.WriteLine("Foreign bundle protected");
        }

        private static string NewRoot(string parent)
        {
            string root = Path.Combine(parent, Guid.NewGuid().ToString("N"));
            Check(!Directory.Exists(root) && !File.Exists(root), "Sandbox path is already occupied");
            Directory.CreateDirectory(root);
            return root;
        }

        private static void CheckLocation(DeploymentEngine engine, string expected, bool shared,
                                          bool installed, bool other)
        {
            Check(engine.IsShared == shared &&
                  String.Equals(Path.GetFullPath(engine.Destination).TrimEnd('\\'), expected,
                                StringComparison.OrdinalIgnoreCase),
                  "Wrong deployment scope or destination. Aborting before any changes.");
            var state = engine.GetStatus();
            Check(state.Installed == installed && state.HasOtherCopy == other,
                  "Unexpected active/other copy detection at " + expected + ". " + state.Message);
        }

        private static void ExerciseLocations(string parent)
        {
            // Sibling sandboxes keep staging paths short, including the Python runtime.
            var user = NewRoot(parent);
            var shared = NewRoot(parent);
            var personal = Path.Combine(user, "VST3", "Chordior Monitor.vst3");
            var system = Path.Combine(shared, "VST3", "Chordior Monitor.vst3");
            var binary = Path.Combine("Contents", "x86_64-win", "Chordior Monitor.vst3");
            var engine = new DeploymentEngine(user, shared);
            CheckLocation(engine, system, true, false, false);
            engine.ToggleLocation();
            CheckLocation(engine, personal, false, false, false);
            engine.Install(Ignore);
            CheckLocation(engine, personal, false, true, false);
            string hash = Digest(Path.Combine(personal, binary));

            engine = new DeploymentEngine(user, shared);
            CheckLocation(engine, personal, false, true, false);
            engine.ToggleLocation();
            CheckLocation(engine, system, true, false, true);
            Denied(delegate { engine.Install(Ignore); }, "system install while user copy exists");
            Check(!Directory.Exists(system) && Digest(Path.Combine(personal, binary)) == hash,
                  "Blocked shared install changed the user copy");

            // Simulate a separately deployed second copy with the isolated, single-root API.
            var second = new DeploymentEngine(shared);
            Check(String.Equals(Path.GetFullPath(second.Destination).TrimEnd('\\'), system,
                                StringComparison.OrdinalIgnoreCase), "Unexpected second sandbox");
            second.Install(Ignore);
            engine = new DeploymentEngine(user, shared);
            CheckLocation(engine, system, true, true, true);
            Denied(delegate { engine.Install(Ignore); }, "shared repair with duplicate copies");
            engine.ToggleLocation();
            CheckLocation(engine, personal, false, true, true);
            Denied(delegate { engine.Install(Ignore); }, "user repair with duplicate copies");
            engine.Uninstall(Ignore);
            Check(!Directory.Exists(personal) && Digest(Path.Combine(system, binary)) == hash,
                  "Removing the user copy affected the shared one");

            engine = new DeploymentEngine(user, shared);
            CheckLocation(engine, system, true, true, false);
            engine.ToggleLocation();
            CheckLocation(engine, personal, false, false, true);
            Denied(delegate { engine.Install(Ignore); }, "user install while shared copy exists");
            Check(!Directory.Exists(personal) && Digest(Path.Combine(system, binary)) == hash,
                  "Blocked user install changed the shared copy");
            var first = new DeploymentEngine(user);
            Check(String.Equals(Path.GetFullPath(first.Destination).TrimEnd('\\'), personal,
                                StringComparison.OrdinalIgnoreCase), "Unexpected user sandbox");
            first.Install(Ignore);
            engine.ToggleLocation();
            CheckLocation(engine, system, true, true, true);
            engine.Uninstall(Ignore);
            Check(!Directory.Exists(system) && Digest(Path.Combine(personal, binary)) == hash,
                  "Removing the shared copy affected the user one");
            engine.ToggleLocation();
            CheckLocation(engine, personal, false, true, false);
            engine.Uninstall(Ignore);
            CheckLocation(new DeploymentEngine(user, shared), system, true, false, false);
            string vendor = Path.Combine(shared, "VST3", "Vendor", "Chordior Monitor.vst3");
            Directory.CreateDirectory(Path.GetDirectoryName(vendor));
            File.WriteAllText(vendor, Sentinel);
            foreach (bool useShared in new[] { false, true })
            {
                if (engine.IsShared != useShared) engine.ToggleLocation();
                var nested = engine.GetStatus();
                Check(!nested.CanManage && nested.HasOtherCopy && nested.Message.Contains(vendor),
                      "The duplicate warning must identify the unmanaged subfolder");
                Denied(delegate { engine.Install(Ignore); }, "installation alongside a vendor copy");
                CheckUserFile(vendor);
            }
            Console.WriteLine("Location selection, duplicate prevention and independent removal OK");
        }

        [STAThread]
        public static int Main(string[] args)
        {
            if (args.Length != 1 || String.IsNullOrWhiteSpace(args[0]) || !Directory.Exists(args[0]))
            {
                Console.Error.WriteLine("Pass one existing project test directory.");
                return 2;
            }
            try
            {
                string parent = Path.GetFullPath(args[0]);
                string root = NewRoot(parent);
                Console.WriteLine("Isolated test directory: {0}", root);
                Exercise(root);
                ExerciseLocations(parent);
                Console.WriteLine("All deployment checks passed");
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex);
                return 1;
            }
        }
    }
}
