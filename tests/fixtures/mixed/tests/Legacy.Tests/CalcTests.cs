using NUnit.Framework;

namespace Legacy.Tests;

[TestFixture]
public class CalcTests
{
    [Test]
    public void Add_ReturnsSum() => Assert.That(Calc.Add(2, 3), Is.EqualTo(5));
}
