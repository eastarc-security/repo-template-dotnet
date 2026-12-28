using Xunit;

namespace DotnetMinimal.Tests;

public class ServiceInfoTests
{
    [Fact]
    public void Name_IsTheGeneratedProjectName()
    {
        Assert.Equal("dotnet-minimal", ServiceInfo.Name);
    }
}
