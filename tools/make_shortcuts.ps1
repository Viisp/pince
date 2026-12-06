# Crée ou met à jour les raccourcis d'une app (bureau, menu Démarrer, épingle de la barre des tâches
# si elle existe) avec le MÊME AppUserModelID que l'app. Windows regroupe alors le bouton épinglé et
# la fenêtre en cours sous une seule icône, avec l'icône de l'app et non celle de Python.
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$AppId,
    [Parameter(Mandatory)][string]$Target,
    [string]$Arguments = "",
    [string]$Icon = "",
    [string]$WorkingDirectory = "",
    [string[]]$Extra = @()
)

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

public static class ShortcutAumid {
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    struct PropertyKey { public Guid fmtid; public uint pid; }

    [StructLayout(LayoutKind.Explicit, Size = 24)]
    struct PropVariant { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr ptr; }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        [PreserveSig] int GetCount(out uint count);
        [PreserveSig] int GetAt(uint i, out PropertyKey key);
        [PreserveSig] int GetValue(ref PropertyKey key, out PropVariant v);
        [PreserveSig] int SetValue(ref PropertyKey key, ref PropVariant v);
        [PreserveSig] int Commit();
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    [DllImport("ole32.dll")] static extern int PropVariantClear(ref PropVariant pv);

    public static void Set(string path, string aumid) {
        object link = new ShellLink();
        var file = (IPersistFile)link;
        file.Load(path, 2);
        var store = (IPropertyStore)link;
        var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
        var pv = new PropVariant { vt = 31, ptr = Marshal.StringToCoTaskMemUni(aumid) };
        Marshal.ThrowExceptionForHR(store.SetValue(ref key, ref pv));
        Marshal.ThrowExceptionForHR(store.Commit());
        PropVariantClear(ref pv);
        file.Save(path, true);
    }
}
"@

$ws = New-Object -ComObject WScript.Shell
$pinned = "$env:APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\$Name.lnk"
$targets = @(
    "$([Environment]::GetFolderPath('Desktop'))\$Name.lnk",
    "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\$Name.lnk"
) + $Extra
if (Test-Path $pinned) { $targets += $pinned }

foreach ($path in $targets) {
    $created = -not (Test-Path $path)
    $l = $ws.CreateShortcut($path)
    $l.TargetPath = $Target
    $l.Arguments = $Arguments
    if ($WorkingDirectory) { $l.WorkingDirectory = $WorkingDirectory }
    if ($Icon) { $l.IconLocation = "$Icon,0" }
    $l.Description = $Name
    $l.Save()
    [ShortcutAumid]::Set($path, $AppId)
    "$path : identité $AppId" + $(if ($created) { " (créé)" } else { " (mis à jour)" })
}
