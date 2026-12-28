namespace Legacy;

public static class Calc
{
    public static int Add(int a, int b) => a + b;

    // Deliberately NOT covered by any test. A fixture where everything is
    // covered cannot tell a working collector from a broken one — both report
    // 100%. This branch is what makes the measured rate meaningful.
    public static int Subtract(int a, int b) => a - b;
}
