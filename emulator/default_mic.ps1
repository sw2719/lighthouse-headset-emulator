# The default recording device for each of Windows' three uses of it, as "id|id|id"; or sets them back: -Set "id|id|id"
param([string]$Set)
Add-Type @'
using System; using System.Runtime.InteropServices;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class Enumerator {}
[ComImport, Guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")] class PolicyConfig {}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IEnumerator { int a(); [PreserveSig] int GetDefault(int flow, int role, out IDevice d); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IDevice { int a(); int b(); [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id); }
[Guid("F8679F50-850A-41CF-9C72-430F290290C8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IPolicyConfig { int a(); int b(); int c(); int d(); int e(); int f(); int g(); int h(); int i(); int j();
  [PreserveSig] int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string id, int role); }
public class Mic {
  public static string Get(int role) { IDevice d; if (((IEnumerator)(object)new Enumerator()).GetDefault(1, role, out d) != 0) return ""; string s; d.GetId(out s); return s; }
  public static int Set(string id, int role) { return ((IPolicyConfig)(object)new PolicyConfig()).SetDefaultEndpoint(id, role); }
}
'@
if ($Set) { $i = 0; foreach ($id in $Set.Split('|')) { if ($id -and [Mic]::Get($i) -ne $id) { if ([Mic]::Set($id, $i) -ne 0) { exit 1 } }; $i++ } }
(0..2 | ForEach-Object { [Mic]::Get($_) }) -join '|'
