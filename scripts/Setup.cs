// Offline, current-user setup. No files are installed until Install is clicked.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class Package {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool GetDiskFreeSpaceEx(string path, out ulong available, out ulong total, out ulong free);
    internal readonly string Folder, Program;
    internal readonly long Bytes, Required, Reserve;
    readonly int longest;
    static Stream Payload() { return Assembly.GetExecutingAssembly().GetManifestResourceStream("Portable.zip"); }

    internal Package() {
        using (var zip = new ZipArchive(Payload(), ZipArchiveMode.Read)) {
            var exe = zip.Entries.Single(e => e.FullName.Split('/').Length == 2 &&
                e.FullName.StartsWith("AstroCut-") && e.FullName.EndsWith(".exe"));
            Folder = exe.FullName.Split('/')[0];
            Program = exe.Name;
            foreach (var e in zip.Entries) {
                var relative = Relative(e.FullName);
                longest = Math.Max(longest, relative.Length);
                Bytes = checked(Bytes + e.Length);
            }
            Reserve = Math.Max(512L << 20, (Bytes * 15 + 99) / 100);
            Required = checked(Bytes + Reserve + zip.Entries.Count * 65536L);
        }
    }
    string Relative(string name) {
        if (!name.StartsWith(Folder + "/", StringComparison.Ordinal) || name.Contains("\\") || name.Contains(":")
            || name.TrimEnd('/').Split('/').Any(p => p.Length == 0 || p.EndsWith(".") || p.EndsWith(" ")))
            throw new InvalidDataException("Invalid package path.");
        return name.Substring(Folder.Length + 1).Replace('/', '\\');
    }
    internal string Destination(string input) {
        var text = input.Trim();
        if (text.Length < 4 || text[1] != ':' || text[2] != '\\' || !Char.IsLetter(text[0]) ||
            text.Substring(3).TrimEnd('\\').Split('\\').Any(p => p.Length == 0 || p.EndsWith(".") ||
                p.EndsWith(" ") || p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0))
            throw new IOException("Choose a new folder on a local drive.");
        var path = Path.GetFullPath(text).TrimEnd('\\');
        if (Directory.Exists(path) || File.Exists(path))
            throw new IOException("Already exists. Choose a new folder to keep existing files safe.");
        var parent = Path.GetDirectoryName(path);
        if (!Directory.Exists(parent)) throw new IOException("Choose an existing parent folder.");
        if (Math.Max(parent.Length + 40, path.Length) + longest >= 258)
            throw new IOException("Choose a shorter installation path.");
        return path;
    }
    internal long Available(string path) {
        ulong available, total, free;
        if (!GetDiskFreeSpaceEx(Path.GetDirectoryName(path).TrimEnd('\\') + "\\", out available, out total, out free))
            throw new Win32Exception();
        return (long)available;
    }
    internal bool Fits(long available) { return available >= Required; }
    internal string Install(string input, Action<int> progress) {
        string path = Destination(input);
        if (!Fits(Available(path))) throw new IOException("Not enough free space. Choose another drive.");
        using (var sha = SHA256.Create())
        using (var source = Payload()) {
            string digest = BitConverter.ToString(sha.ComputeHash(source)).Replace("-", "");
            if (!String.Equals(digest, BuildInfo.Digest, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("The package is damaged. Download Setup again.");
        }
        string stage = Path.Combine(Path.GetDirectoryName(path), ".ac-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try {
            long done = 0;
            using (var zip = new ZipArchive(Payload(), ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    if (entry.Name.Length == 0) continue;
                    string output = Path.Combine(stage, Relative(entry.FullName));
                    Directory.CreateDirectory(Path.GetDirectoryName(output));
                    using (var file = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    using (var source = entry.Open()) {
                        source.CopyTo(file);
                        if (file.Length != entry.Length) throw new InvalidDataException("Incomplete file.");
                    }
                    done += entry.Length;
                    progress((int)(done * 100 / Bytes));
                }
            }
            Directory.Move(stage, path);
        } catch {
            // Only this invocation's unpublished directory can be removed.
            try { Directory.Delete(stage, true); } catch (IOException) {} catch (UnauthorizedAccessException) {}
            throw;
        }
        return Path.Combine(path, Program);
    }
}

internal sealed class Setup : Form {
    readonly Package package = new Package();
    readonly TextBox path = new TextBox();
    readonly Label disk = new Label();
    readonly Button browse = new Button(), install = new Button(), cancel = new Button();
    readonly ProgressBar progress = new ProgressBar();
    readonly CheckBox shortcut = new CheckBox();
    bool busy;
    string installed;
    static string Amount(long n) { return (n / 1048576.0).ToString("N1") + " MiB"; }
    Label Line(string text, int y, int height) {
        var line = new Label {Text=text, AutoSize=false};
        line.SetBounds(26,y,588,height);
        Controls.Add(line);
        return line;
    }
    internal Setup() {
        Text = "AstroCut Setup";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        ClientSize = new Size(640, 434);
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScaleDimensions = new SizeF(96,96);
        BackColor = Color.FromArgb(28,31,37);
        ForeColor = Color.WhiteSmoke;
        Line("Install AstroCut  " + BuildInfo.Version, 20, 42).Font = new Font(Font.FontFamily, 18, FontStyle.Bold);
        Line("Offline setup for this account. Nothing is installed until you choose Install.", 70, 26);
        Line("Setup file   " + Amount(new FileInfo(Application.ExecutablePath).Length) +
             "     •     Additional download   0 B     •     App   " + Amount(package.Bytes), 98, 28);
        Line("Installation folder", 141, 24);
        path.SetBounds(26, 168, 473, 30);
        browse.SetBounds(508, 165, 106, 32);
        browse.Text = "Browse…";
        disk.SetBounds(26, 211, 588, 74);
        shortcut.SetBounds(26, 288, 570, 26);
        shortcut.Text = "Create a desktop shortcut";
        shortcut.Checked = true;
        Line("Optional speech models and project media need separate storage.", 320, 25);
        progress.SetBounds(26,350,588,7);
        cancel.SetBounds(356,378,116,36);
        cancel.Text = "Cancel";
        install.SetBounds(482,378,132,36);
        install.Text = "Install";
        Controls.AddRange(new Control[]{path,browse,disk,shortcut,progress,cancel,install});
        foreach (Button b in new[]{browse,install,cancel}) {
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderSize = 0;
            b.BackColor = b == install ? Color.FromArgb(24,103,205) : Color.FromArgb(64,69,80);
        }
        CancelButton = cancel;
        cancel.Click += delegate { Close(); };
        browse.Click += delegate {
            using (var dialog = new FolderBrowserDialog {Description="Choose where to create the AstroCut folder",ShowNewFolderButton=false}) {
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    path.Text = Path.Combine(dialog.SelectedPath, package.Folder);
            }
        };
        path.TextChanged += delegate { CheckSpace(); };
        path.Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),package.Folder);
        install.Click += Install;
        FormClosing += delegate(object sender, FormClosingEventArgs e) { e.Cancel = busy; };
    }
    void CheckSpace() {
        install.Enabled = false;
        disk.ForeColor = Color.LightSalmon;
        try {
            string target = package.Destination(path.Text);
            long available = package.Available(target);
            install.Enabled = package.Fits(available);
            if (install.Enabled) disk.ForeColor = Color.LightGreen;
            disk.Text = "Required   " + Amount(package.Required) + "   (includes " + Amount(package.Reserve) +
                        " reserve and file allocation)\nAvailable   " + Amount(available) +
                        (install.Enabled ? "     •     Enough space" : "     •     Free another " + Amount(package.Required-available));
        } catch (Exception ex) { disk.Text = ex.Message; }
    }
    async void Install(object sender, EventArgs e) {
        if (installed != null) {
            try { Process.Start(new ProcessStartInfo(installed) {WorkingDirectory=Path.GetDirectoryName(installed)}); Close(); }
            catch (Exception ex) { MessageBox.Show(this, ex.Message); }
            return;
        }
        CheckSpace();
        if (!install.Enabled) return;
        busy = true;
        install.Enabled = cancel.Enabled = browse.Enabled = path.Enabled = shortcut.Enabled = false;
        string target = path.Text;
        disk.Text = "Verifying and installing bundled files…";
        try {
            IProgress<int> updates = new Progress<int>(value => progress.Value = value);
            installed = await Task.Run(() => package.Install(target, updates.Report));
            disk.Text = "Installed successfully. Choose Open AstroCut or run the app from the folder above.";
            install.Text = "Open AstroCut";
            cancel.Text = "Close";
            if (shortcut.Checked) {
                try {
                    string link = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), package.Folder+".lnk");
                    if (File.Exists(link)) throw new IOException();
                    dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                    dynamic item = shell.CreateShortcut(link);
                    item.TargetPath = installed;
                    item.WorkingDirectory = Path.GetDirectoryName(installed);
                    item.Save();
                } catch { disk.Text += "\nDesktop shortcut was not created."; }
            }
        } catch (Exception ex) {
            MessageBox.Show(this, ex.Message, "Installation failed", MessageBoxButtons.OK, MessageBoxIcon.Error);
            browse.Enabled = path.Enabled = shortcut.Enabled = true;
            progress.Value = 0;
            CheckSpace();
        } finally { busy = false; cancel.Enabled = true; if (installed != null) install.Enabled = true; }
    }
    [STAThread]
    static void Main() {
        Application.EnableVisualStyles();
        try { Application.Run(new Setup()); }
        catch (Exception ex) { MessageBox.Show(ex.Message, "AstroCut Setup", MessageBoxButtons.OK, MessageBoxIcon.Error); }
    }
}
