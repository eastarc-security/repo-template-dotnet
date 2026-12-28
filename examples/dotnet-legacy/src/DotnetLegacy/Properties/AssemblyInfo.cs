using System.Reflection;
using System.Runtime.InteropServices;

// Assembly metadata lives in this file for non-SDK projects. SDK-style projects
// generate it from MSBuild properties instead, which is why this file exists
// only for the netframework-legacy flavor.
//
// These attributes are also the package manifest's source of truth: a .nuspec
// beside the project reads Title, Description and Company through $-tokens at
// pack time. Removing Company breaks packing rather than the build.

[assembly: AssemblyTitle("DotnetLegacy")]
[assembly: AssemblyDescription("Example output of the paved-road template")]
[assembly: AssemblyProduct("DotnetLegacy")]
[assembly: AssemblyCompany("your-org")]
[assembly: AssemblyCulture("")]

// Not exposed to COM. Set this per-type rather than assembly-wide if any type
// genuinely needs to be visible.
[assembly: ComVisible(false)]

[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]
