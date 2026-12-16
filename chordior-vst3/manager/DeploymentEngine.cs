using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace Chordior.Deployment
{
    public sealed class InstallStatus
    {
        public bool Installed { get; internal set; }
        public bool CanManage { get; internal set; }
        public bool Busy { get; internal set; }
        public bool SameVersion { get; internal set; }
        public bool IsNewer { get; internal set; }
        public bool HasOtherCopy { get; internal set; }
        public bool HasLegacyInsert { get; internal set; }
        public string CurrentVersion { get; internal set; }
        public string Message { get; internal set; }
    }

    public sealed class DeploymentEngine
    {
        internal const string Bundle = "Chordior Monitor.vst3";
        const string ClassId = "49E71FB2BB7640C6BC88A245A210BE72";
        const string LegacyInsertId = "6BC54C9175304038A32E32AF94361D39";
        const string LegacySnapshot = @"Contents\Resources\Snapshots\" + LegacyInsertId + "_snapshot_1.5x.png";
        const string Module = @"Contents\x86_64-win\Chordior Monitor.vst3";
        const string View = @"Contents\Resources\ChordiorView\ChordiorView.exe";
        const string Info = @"Contents\Resources\moduleinfo.json";
        const string Receipt = @"Contents\Resources\ChordiorMonitor.files";
        const string InUse = "插件正在使用中或被锁定。请关闭宿主和插件窗口后重试。";
        const string Unknown = "同名位置包含无法识别的文件，已保留原内容。";
        const string BusyPath = "安装路径包含目录链接，请先检查插件文件夹。";
        static readonly StringComparer Names = StringComparer.OrdinalIgnoreCase;
        readonly Dictionary<string, string> hashes = new Dictionary<string, string>(Names);
        readonly Dictionary<string, string> legacyExtras = new Dictionary<string, string>(Names);
        readonly string userCommon, sharedCommon, manifest;
        string common, root;
        readonly bool standardLocation;
        public bool IsShared { get; private set; }
        public bool CanSwitch { get { return sharedCommon != null && !SharedOnly; } }
        internal bool SharedOnly { get; private set; }
        public bool NeedsElevation
        {
            get
            {
                if (!standardLocation || !IsShared) return false;
                using (WindowsIdentity id = WindowsIdentity.GetCurrent())
                    return !new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
            }
        }
        public string Version { get; private set; }
        public string Destination { get; private set; }

        [DllImport("shell32.dll")]
        static extern int SHGetKnownFolderPath(ref Guid id, uint flags, IntPtr token, out IntPtr path);

        static string CommonPrograms()
        {
            Guid id = new Guid("bcbd3057-ca5c-4622-b42d-bc56db0ae516");
            IntPtr p;
            int result = SHGetKnownFolderPath(ref id, 0x4000, IntPtr.Zero, out p); // DONT_VERIFY
            try
            {
                if (result == 0 && p != IntPtr.Zero) return Marshal.PtrToStringUni(p);
            }
            finally { if (p != IntPtr.Zero) Marshal.FreeCoTaskMem(p); }
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                @"Programs\Common");
        }

        // This executable is x64. CommonProgramFiles resolves to the native
        // 64-bit plug-in location, never the 32-bit compatibility directory.
        public DeploymentEngine() : this(false) { }

        internal DeploymentEngine(bool sharedOnly)
            : this(CommonPrograms(), Environment.GetFolderPath(Environment.SpecialFolder.CommonProgramFiles))
        {
            standardLocation = true;
            SharedOnly = sharedOnly;
            if (sharedOnly) SelectLocation(true);
        }

        internal DeploymentEngine(string commonRoot) : this(commonRoot, null) { }

        static string AbsoluteRoot(string path)
        {
            if (String.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path))
                throw new IOException("无法定位 VST3 插件目录。");
            return Path.GetFullPath(path);
        }

        static bool HasBundle(string basePath)
        {
            string path = Path.Combine(basePath, "VST3", Bundle);
            return Directory.Exists(path) || File.Exists(path);
        }

        void SelectLocation(bool shared)
        {
            IsShared = shared;
            common = shared ? sharedCommon : userCommon;
            root = Path.Combine(common, "VST3");
            Destination = Path.Combine(root, Bundle);
        }

        public void ToggleLocation()
        {
            if (CanSwitch) SelectLocation(!IsShared);
        }

        internal DeploymentEngine(string userCommon, string sharedCommon)
        {
            this.userCommon = AbsoluteRoot(userCommon);
            this.sharedCommon = sharedCommon == null ? null : AbsoluteRoot(sharedCommon);
            // New installs use the shared directory. Follow a sole 1.0 user
            // install for maintenance instead of silently installing twice.
            SelectLocation(this.sharedCommon != null &&
                (HasBundle(this.sharedCommon) || !HasBundle(this.userCommon)));
            using (var reader = new StreamReader(Resource("Payload.files"), Encoding.UTF8))
                manifest = reader.ReadToEnd();
            Version = ParseManifest(manifest, hashes);
            if (!hashes.ContainsKey(Module) || !hashes.ContainsKey(View) || !hashes.ContainsKey(Info))
                throw new InvalidDataException("插件清单不完整。");
            using (var reader = new StreamReader(Resource("Legacy-1.0.0.files"), Encoding.UTF8))
                if (ParseManifest(reader.ReadToEnd(), legacyExtras) != "1.0.0")
                    throw new InvalidDataException("旧版插件清单无效。");
        }

        static Stream Resource(string name)
        {
            Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
            if (s == null) throw new InvalidDataException("管理器缺少插件资源，请重新获取完整程序。");
            return s;
        }

        static string ParseManifest(string raw, Dictionary<string, string> files)
        {
            var lines = raw.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
            if (lines.Length < 4 || lines[0] != ClassId) throw new InvalidDataException(Unknown);
            System.Version version;
            if (!System.Version.TryParse(lines[1], out version)) throw new InvalidDataException(Unknown);
            foreach (string line in lines.Skip(2))
            {
                if (line.Length < 67 || line[64] != '\t') throw new InvalidDataException(Unknown);
                string rel = line.Substring(65).Replace('/', '\\');
                if (!SafeName(rel) || files.ContainsKey(rel)) throw new InvalidDataException(Unknown);
                files.Add(rel, line.Substring(0, 64));
            }
            return version.ToString();
        }

        static bool SafeName(string rel)
        {
            return rel.StartsWith(@"Contents\", StringComparison.OrdinalIgnoreCase) &&
                   rel.IndexOfAny(new[] { ':', '*', '?', '"', '<', '>', '|', '\0' }) < 0 &&
                   rel.Split('\\').All(s => s.Length != 0 && s != "." && s != ".." &&
                                       !s.EndsWith(".") && !s.EndsWith(" "));
        }

        static string Field(string raw, string key)
        {
            return Regex.Match(raw, "\"" + key + "\"\\s*:\\s*\"([^\"]+)\"").Groups[1].Value;
        }

        static string ReadSmall(string file)
        {
            if (new FileInfo(file).Length > 1048576) throw new InvalidDataException(Unknown);
            return File.ReadAllText(file, Encoding.UTF8);
        }

        // Hand-copied dual-class releases have no receipt. Only their original
        // thumbnails at the exact retired path are part of this migration.
        static string LegacySnapshotHash(string version)
        {
            switch (version)
            {
                case "1.1.0":
                case "1.2.0":
                    return "71FA4ED67A6655426B9DBDD35569E8F2938BB9A7096530F4AEAA410EF6DCE6B5";
                case "1.3.0":
                case "1.4.0":
                    return "9D00732D9EB391283226D611B48F61BFB44343032A8A2F91A8AF35A88ADC5AC6";
                default: return null;
            }
        }

        static void CheckPath(string folder)
        {
            for (var d = new DirectoryInfo(folder); d != null; d = d.Parent)
            {
                try
                {
                    var flags = File.GetAttributes(d.FullName);
                    if ((flags & FileAttributes.ReparsePoint) != 0) throw new IOException(BusyPath);
                    if ((flags & FileAttributes.Directory) == 0) throw new IOException(Unknown);
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
            }
        }

        // Walk one level at a time. Never follow junctions, including in previously
        // installed bundles. Never schedule an unknown file for replacement.
        static IEnumerable<string> Walk(string path)
        {
            foreach (string item in Directory.EnumerateFileSystemEntries(path))
            {
                FileAttributes a = File.GetAttributes(item);
                if ((a & FileAttributes.ReparsePoint) != 0) throw new IOException(BusyPath);
                if ((a & FileAttributes.Directory) == 0) yield return item;
                else foreach (string nested in Walk(item)) yield return nested;
            }
        }

        bool Locked(string path)
        {
            if (!File.Exists(path)) return false;
            try
            {
                // Non-elevated inspection of a system install is read-only.
                // Repeat the full check before replacing a loaded DLL.
                var access = NeedsElevation ? FileAccess.Read : FileAccess.ReadWrite;
                using (File.Open(path, FileMode.Open, access, FileShare.None)) { }
                return false;
            }
            catch (IOException) { return true; }
            catch (UnauthorizedAccessException)
            {
                throw new UnauthorizedAccessException("没有访问所选插件目录的权限。");
            }
        }

        // Check both standard roots and one vendor level. Never walk into
        // another vendor's bundle or follow a junction to a custom location.
        string OtherCopyWarning()
        {
            foreach (var parent in new[] { userCommon, sharedCommon })
            {
                if (parent == null) continue;
                string baseDir = Path.Combine(parent, "VST3");
                if (!Directory.Exists(baseDir)) continue;
                if (!Names.Equals(baseDir, root) && HasBundle(parent))
                    return "其他目录已有同名插件，请切换到原目录管理。";
                foreach (string folder in Directory.EnumerateDirectories(baseDir))
                {
                    if (folder.EndsWith(".vst3", StringComparison.OrdinalIgnoreCase) ||
                        (File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) continue;
                    string candidate = Path.Combine(folder, Bundle);
                    if (File.Exists(candidate) || Directory.Exists(candidate))
                        return "请手动管理子目录中的副本　" + candidate;
                }
            }
            return null;
        }

        public InstallStatus GetStatus()
        {
            var status = new InstallStatus { CurrentVersion = "", Message = "" };
            try
            {
                CheckPath(Destination);
                if (hashes.Keys.Any(s => Path.Combine(Destination, s).Length >= 260))
                    throw new IOException("所选目录路径过长，无法安全部署完整插件。");
                string warning = OtherCopyWarning();
                status.HasOtherCopy = warning != null;
                if (!Directory.Exists(Destination))
                {
                    if (status.HasOtherCopy) throw new IOException(warning);
                    status.CanManage = true;
                    return status;
                }

                var files = Walk(Destination).ToList();
                string info = Path.Combine(Destination, Info);
                string receipt = Path.Combine(Destination, Receipt);
                string version = null;
                var known = new Dictionary<string, string>(Names);
                if (File.Exists(receipt))
                    version = ParseManifest(ReadSmall(receipt), known);
                if (File.Exists(info))
                {
                    string raw = ReadSmall(info);
                    if (Field(raw, "CID") != ClassId || Field(raw, "Name") != "Chordior Monitor" ||
                        Field(raw, "Vendor") != "Chordior") throw new InvalidDataException(Unknown);
                    version = Field(raw, "Version");
                    status.HasLegacyInsert = raw.IndexOf(LegacyInsertId, StringComparison.OrdinalIgnoreCase) >= 0;
                }
                // Unmanaged (hand-copied) 1.0 bundles have no receipt. For them
                // a matching module description and a native module are mandatory.
                System.Version existing;
                if (!System.Version.TryParse(version, out existing) ||
                    (known.Count == 0 && !File.Exists(Path.Combine(Destination, Module))))
                    throw new InvalidDataException(Unknown);
                status.CurrentVersion = existing.ToString();
                status.HasLegacyInsert |= known.ContainsKey(LegacySnapshot);
                status.Installed = true;
                if (status.HasOtherCopy)
                    status.Message = "发现多个副本。请核对所选目录，仅卸载不需要的一份。";
                int compare = existing.CompareTo(new System.Version(Version));
                status.IsNewer = compare > 0;
                status.SameVersion = compare == 0;
                // A hand-copied 1.0.0 has no inventory. The original package included
                // optional Qt files which may be removed only at their exact paths
                // and only if the content still matches the original release.
                bool legacyManual = known.Count == 0 && version == "1.0.0";
                foreach (string file in files)
                {
                    string rel = file.Substring(Destination.Length + 1);
                    if (Names.Equals(rel, Receipt) || hashes.ContainsKey(rel))
                        continue;
                    string expected = null;
                    if (!known.TryGetValue(rel, out expected))
                    {
                        if (legacyManual) legacyExtras.TryGetValue(rel, out expected);
                        else if (known.Count == 0 && status.HasLegacyInsert && Names.Equals(rel, LegacySnapshot))
                            expected = LegacySnapshotHash(version);
                    }
                    if (expected != null)
                    {
                        using (var input = File.OpenRead(file))
                            if (Names.Equals(Hash(input), expected)) continue;
                    }
                    throw new IOException("插件目录中有额外文件，请先移出 " + Path.GetFileName(file) + "。");
                }
                if (Locked(Path.Combine(Destination, Module)) || Locked(Path.Combine(Destination, View)))
                {
                    status.Busy = true;
                    status.Message = InUse;
                    return status;
                }
                status.CanManage = true;
                return status;
            }
            catch (UnauthorizedAccessException) { status.Message = "无法访问目标目录，请检查当前用户权限。"; }
            catch (Exception ex) { status.Message = ex.Message; }
            return status;
        }

        static string Hash(Stream stream)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
        }

        void Extract(string stage, Action<int> progress)
        {
            var remaining = new HashSet<string>(hashes.Keys, Names);
            using (Stream resource = Resource("Payload.zip"))
            using (var zip = new ZipArchive(resource, ZipArchiveMode.Read, false))
            {
                string prefix = Bundle + "/";
                int last = 0;
                foreach (var entry in zip.Entries)
                {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal)) continue;
                    string rel = entry.FullName.Substring(prefix.Length).Replace('/', '\\');
                    if (!remaining.Remove(rel)) throw new InvalidDataException("压缩包与文件清单不一致。");
                    string file = Path.GetFullPath(Path.Combine(stage, rel));
                    if (!file.StartsWith(stage + "\\", StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException(Unknown);
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    using (var input = entry.Open())
                    using (var output = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                        input.CopyTo(output);
                    using (var copy = File.OpenRead(file))
                        if (!Names.Equals(Hash(copy), hashes[rel]))
                            throw new InvalidDataException("插件文件校验失败，请重新获取管理器。");
                    int step = 86 * (hashes.Count - remaining.Count) / hashes.Count;
                    if (step > last) { last = step; progress(step); }
                }
            }
            if (remaining.Count != 0) throw new InvalidDataException("安装包缺少插件文件。");
            File.WriteAllText(Path.Combine(stage, Receipt), manifest, new UTF8Encoding(false));
        }

        public void Install(Action<int> progress) { Deploy(false, progress); }
        public void Uninstall(Action<int> progress) { Deploy(true, progress); }

        static void Validate(InstallStatus s, bool remove)
        {
            if (!s.CanManage || s.Busy) throw new IOException(s.Message);
            if (s.HasOtherCopy && !remove) throw new IOException(s.Message);
            if (s.IsNewer && !remove) throw new IOException("已安装的版本更新，已阻止降级。");
            if (!s.Installed && remove) throw new IOException("所选目录尚未安装插件。");
        }

        void Deploy(bool remove, Action<int> progress)
        {
            if (NeedsElevation) throw new UnauthorizedAccessException("公共 VST3 目录需要管理员权限。");
            if (progress == null) progress = delegate { };
            using (var gate = new Mutex(false, @"Local\ChordiorMonitorDeployment-" + ClassId))
            {
                bool entered = false;
                try
                {
                    try { entered = gate.WaitOne(0); }
                    catch (AbandonedMutexException) { entered = true; }
                    if (!entered) throw new IOException("另一个管理器正在操作，请稍后重试。");
                    var initial = GetStatus();
                    Validate(initial, remove);
                    if (initial.Installed && Walk(Destination).Any(Locked)) throw new IOException(InUse);
                    string transaction = Path.GetFullPath(Path.Combine(common,
                        ".ChordiorMonitor-" + Guid.NewGuid().ToString("N")));
                    if (transaction.Length + 7 + hashes.Keys.Max(s => s.Length) >= 260)
                        throw new IOException("暂存路径过长，已取消操作。");
                    CheckPath(transaction);
                    if (Directory.Exists(transaction)) throw new IOException("暂存位置已被占用。");
                    Directory.CreateDirectory(transaction);
                    string stage = Path.Combine(transaction, "new");
                    string old = Path.Combine(transaction, "old");
                    bool complete = false;
                    try
                    {
                        progress(0);
                        if (!remove) Extract(stage, progress);
                        else progress(45);
                        var now = GetStatus();
                        Validate(now, remove);
                        if (initial.Installed != now.Installed || initial.CurrentVersion != now.CurrentVersion)
                            throw new IOException("安装目录已更改，请刷新后重试。");
                        Directory.CreateDirectory(root);
                        CheckPath(root);
                        if (now.Installed) Directory.Move(Destination, old);
                        try
                        {
                            progress(92);
                            if (!remove) Directory.Move(stage, Destination);
                            complete = true;
                        }
                        catch
                        {
                            if (Directory.Exists(old) && !Directory.Exists(Destination))
                                Directory.Move(old, Destination);
                            throw;
                        }
                    }
                    finally
                    {
                        // On a failed rollback retain the old copy outside the VST
                        // scan path. Never remove the destination or its parent.
                        if (complete || !Directory.Exists(old))
                            RemoveTransaction(transaction);
                        else throw new IOException("旧版已保留，请检查 " + old);
                    }
                    progress(100);
                }
                finally { if (entered) gate.ReleaseMutex(); }
            }
        }

        void RemoveTransaction(string transaction)
        {
            var path = new DirectoryInfo(Path.GetFullPath(transaction));
            if (!Names.Equals(path.Parent.FullName, new DirectoryInfo(common).FullName) ||
                !Regex.IsMatch(path.Name, @"^\.ChordiorMonitor-[a-f0-9]{32}$"))
                throw new IOException("暂存位置校验失败。");
            CheckPath(path.FullName);
            // Refuse links before deleting anything, including from old bundles.
            foreach (string file in Walk(path.FullName).ToArray()) File.Delete(file);
            RemoveEmpty(path.FullName);
        }

        static void RemoveEmpty(string path)
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException(BusyPath);
            foreach (string folder in Directory.GetDirectories(path)) RemoveEmpty(folder);
            Directory.Delete(path, false);
        }
    }
}
