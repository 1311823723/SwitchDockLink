// One short-lived Windows lease. The app and QEMU stay unprivileged.
// Compile using scripts/build.ps1. No shell, persistent agent or scheduled task.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Management;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32;

internal static class BluetoothLease
{
    const string Digest = "1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938";
    const string Product = "{EA1D5623-E6A7-4E4A-9259-E39722050300}";
    static readonly string Programs = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
    static readonly string Usb = Path.Combine(Programs, @"usbipd-win\usbipd.exe");
    static readonly string MsiExec = Path.Combine(Environment.SystemDirectory, "msiexec.exe");
    static readonly Regex Hex = new Regex(@"\A[0-9a-f]{64}\z");
    static readonly Regex Bus = new Regex(@"\A[0-9]+-[0-9]+\z");
    static EventWaitHandle Stop, Ready, Pulse;
    static string Hash(byte[] b)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(b)).Replace("-", "").ToLowerInvariant();
    }

    static string Key(string instance)
    {
        return Hash(Encoding.UTF8.GetBytes(instance.ToUpperInvariant()));
    }

    static bool IsRadio(string key)
    {
        using (var search = new ManagementObjectSearcher(
            "SELECT DeviceId,ConfigManagerErrorCode FROM Win32_PnPEntity WHERE PNPClass='Bluetooth'"))
        using (var rows = search.Get())
        {
            foreach (ManagementObject row in rows) {
                string id = (string) row["DeviceID"];
                if (id != null && id.StartsWith(@"USB\VID_", StringComparison.OrdinalIgnoreCase)
                    && Key(id) == key && Convert.ToInt32(row["ConfigManagerErrorCode"]) == 0) return true;
            }
        }
        return false;
    }

    static bool Registered()
    {
        using (var k = Registry.LocalMachine.OpenSubKey(
            @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\" + Product))
            return k != null;
    }

    static int Msi(string args)
    {
        using (var p = Process.Start(new ProcessStartInfo(MsiExec,
            args + " REBOOT=ReallySuppress /qn /norestart") {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory
        })) { p.WaitForExit(); return p.ExitCode; }
    }

    static int Install(string file)
    {
        // Never execute an installer in a user-writable directory as administrator.
        var fi = new FileInfo(file);
        if (!fi.Exists || fi.Length != 4501504L || fi.Name != "usbipd.msi") return 12;
        byte[] data = File.ReadAllBytes(fi.FullName);
        if (Hash(data) != Digest) return 12;
        string dir = Path.Combine(Programs, "SwitchDockLink-Tmp-" + Guid.NewGuid().ToString("N"));
        string package = Path.Combine(dir, "usbipd.msi");
        Directory.CreateDirectory(dir);
        try {
            using (var f = new FileStream(package, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                f.Write(data, 0, data.Length);
            return Msi("/i \"" + package + "\" ADDLOCAL=Server,Drivers") == 0 ? 0 : 13;
        } finally {
            File.Delete(package);
            Directory.Delete(dir);
        }
    }

    static string Run(string command)
    {
        using (var p = new Process()) {
            p.StartInfo = new ProcessStartInfo(Usb, command) {
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, UseShellExecute = false,
                CreateNoWindow = true, WorkingDirectory = Path.GetDirectoryName(Usb)
            };
            p.Start();
            var stdout = p.StandardOutput.ReadToEndAsync();
            var stderr = p.StandardError.ReadToEndAsync();
            if (!p.WaitForExit(20000)) { p.Kill(); throw new TimeoutException(); }
            if (p.ExitCode != 0) throw new IOException("USB/IP command failed");
            stderr.Wait();
            return stdout.Result;
        }
    }

    sealed class Device {
        public string BusId {get;set;}
        public string InstanceId {get;set;}
        public string PersistedGuid {get;set;}
        public string ClientIPAddress {get;set;}
        public bool IsForced {get;set;}
        public bool Busy {get {return IsForced || !String.IsNullOrEmpty(PersistedGuid) ||
            !String.IsNullOrEmpty(ClientIPAddress);}}
    }
    sealed class State {public Device[] Devices {get;set;}}
    static Device[] Devices()
    {
        return new JavaScriptSerializer().Deserialize<State>(Run("state")).Devices;
    }
    static Device Match(Device[] devices, string hash)
    {
        return devices.SingleOrDefault(d => !String.IsNullOrEmpty(d.InstanceId) && Key(d.InstanceId)==hash);
    }

    static void BlockExternal(string name, bool add)
    {
        // Windows normally excludes loopback traffic from firewall ingress rules.
        dynamic policy = Activator.CreateInstance(Type.GetTypeFromProgID("HNetCfg.FwPolicy2"));
        if (!add) { policy.Rules.Remove(name); return; }
        foreach (int profile in new int[]{1,2,4})
            if (!policy.FirewallEnabled[profile]) throw new InvalidOperationException();
        dynamic rule = Activator.CreateInstance(Type.GetTypeFromProgID("HNetCfg.FWRule"));
        rule.Name = name;
        rule.ApplicationName = Usb;
        rule.Protocol = 6;
        rule.LocalPorts = "3240";
        rule.Direction = 1;
        rule.Profiles = 0x7fffffff;
        rule.Action = 0;
        rule.Enabled = true;
        policy.Rules.Add(rule);
        dynamic active = policy.Rules.Item(name);
        if (!active.Enabled || active.Action != 0) throw new InvalidOperationException();
    }

    static void Unshare(string key)
    {
        Device item = Match(Devices(), key);
        if (item == null || !item.Busy) return;
        Guid guid;
        if (!Guid.TryParse(item.PersistedGuid, out guid)) throw new IOException();
        if (Bus.IsMatch(item.BusId ?? "")) {
            if (!String.IsNullOrEmpty(item.ClientIPAddress)) {
                try { Run("detach --busid " + item.BusId); }
                catch (IOException) { /* The guest may already have detached. */ }
            }
            item = Match(Devices(), key);
            if (item == null || !item.Busy) return;
            if (Bus.IsMatch(item.BusId ?? "")) Run("unbind --busid " + item.BusId);
            else Run("unbind --guid " + guid.ToString("D"));
        } else Run("unbind --guid " + guid.ToString("D"));
        item = Match(Devices(), key);
        if (item != null && item.Busy) throw new IOException();
    }

    static int Hold(string key, string file)
    {
        bool owned = false, guard = false, bound = false;
        string rule = "SwitchDockLink-LocalOnly-" + Guid.NewGuid().ToString("N");
        int result = 0;
        try {
            if (Stop.WaitOne(0)) return 10;
            if (!IsRadio(key)) return 11;
            if (File.Exists(Usb)) {
                if (!Registered() || Devices().Any(d=>d.Busy)) return 14;
            } else {
                if (Registered() || Directory.Exists(Path.GetDirectoryName(Usb))) return 14;
                using (var k = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\usbipd"))
                    if (k!=null) return 14;
                using (var k = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\VBoxUSBMon"))
                    if (k!=null) return 14;
                owned = true;
            }
            guard = true;
            BlockExternal(rule,true);
            if (owned && !Stop.WaitOne(0)) result = Install(file);
            if (result == 0 && !Stop.WaitOne(0)) {
                Device[] all = Devices();
                Device d = Match(all,key);
                if (d==null || !Bus.IsMatch(d.BusId ?? "") || all.Any(x=>x.Busy)) result = 15;
                else {
                    bound = true;
                    Run("bind --busid " + d.BusId);
                    var after = Match(Devices(),key);
                    if (after==null || String.IsNullOrEmpty(after.PersistedGuid)) throw new IOException();
                    if (!Stop.WaitOne(0)) Ready.Set();
                    var clock = Stopwatch.StartNew();
                    long last = 0;
                    while (!Stop.WaitOne(300)) {
                        if (Pulse.WaitOne(0)) last = clock.ElapsedMilliseconds;
                        if (clock.ElapsedMilliseconds - last > 20000 || clock.Elapsed.TotalMinutes > 25)
                            { result = 16; break; }
                    }
                }
            }
        }
        catch (Exception) {result = bound ? 17 : 18;}
        finally {
            if (bound) {
                try { Unshare(key); }
                catch {
                    Thread.Sleep(1500);
                    try { Unshare(key); } catch { result = 20; }
                }
            }
            if (owned) {
                try {
                    if (Registered() && (Msi("/x " + Product)!=0 || Registered())) result = 20;
                } catch { result = 20; }
            }
            if (guard) {
                try { BlockExternal(rule,false); } catch { result = 20; }
            }
            if (bound) {
                try {
                    for (int i=0; i<12 && !IsRadio(key); i++) Thread.Sleep(500);
                    if (!IsRadio(key)) result = 20;
                } catch { result = 20; }
            }
        }
        return result;
    }

    static EventWaitHandle Event(string name, bool create, EventResetMode mode)
    {
        return create ? new EventWaitHandle(false,mode,name) : EventWaitHandle.OpenExisting(name);
    }

    static int Main(string[] args)
    {
        if (args.Length!=2 && args.Length!=3) return 12;
        bool broker = args.Length==2;
        string tag = broker ? Guid.NewGuid().ToString("N") : args[2];
        if (!Hex.IsMatch(args[0]) || !Regex.IsMatch(tag, @"\A[0-9a-f]{32}\z") ||
            !Regex.IsMatch(args[1], @"\A[A-Za-z]:\\[^""]+\\usbipd\.msi\z")) return 12;
        string name = @"Local\SwitchDockLink-" + tag;
        try {
            Stop = Event(name+"-finish",broker,EventResetMode.ManualReset);
            Ready = Event(name+"-ready",broker,EventResetMode.AutoReset);
            Pulse = Event(name+"-pulse",broker,EventResetMode.AutoReset);
            if (!broker) {
                using (var mutex = new Mutex(false,@"Global\SwitchDockLink-UsbLease")) {
                    try {if(!mutex.WaitOne(0)) return 14;} catch(AbandonedMutexException){}
                    try {return Hold(args[0],args[1]);} finally {mutex.ReleaseMutex();}
                }
            }
            // Only this small guard is elevated. EOF, process death and stalled UI have
            // independent paths to release, even after an abnormal app shutdown.
            var reader = new Thread(() => {
                try {while (Console.ReadLine()=="pulse") Pulse.Set();} finally {Stop.Set();}
            });
            reader.IsBackground=true;
            reader.Start();
            string exe = Process.GetCurrentProcess().MainModule.FileName;
            using (var child=Process.Start(new ProcessStartInfo(exe,
                    args[0]+" \""+args[1]+"\" "+tag) {
                    UseShellExecute=true, Verb="runas", WindowStyle=ProcessWindowStyle.Hidden,
                    WorkingDirectory=Environment.SystemDirectory })) {
                while (!child.WaitForExit(200)) {
                    if (Ready.WaitOne(0)) {Console.WriteLine("BOUND"); Console.Out.Flush();}
                }
                return child.ExitCode;
            }
        } catch (System.ComponentModel.Win32Exception e) {return e.NativeErrorCode==1223 ? 10 : 18;}
        catch { return 18; }
    }
}
