using NUnit.Framework;

namespace DotnetLegacy.Tests;

// NUnit rather than xUnit, because this project declares its dependencies in
// packages.config, which does not resolve transitively. See packages.config for
// why that rules out the xUnit and MSTest adapters here.
public class ServiceInfoTests
{
    [Test]
    public void Name_IsTheGeneratedProjectName()
    {
        Assert.That(ServiceInfo.Name, Is.EqualTo("dotnet-legacy"));
    }
}
