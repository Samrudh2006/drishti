// A local, inert WinForms fixture. Preview only copies the text into a label.
using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class Fixture : Form
{
    private readonly string eventsFile;
    private readonly string moveFile;
    private readonly Label heading = new Label { Text = "Message", AutoSize = true };
    private readonly TextBox message = new TextBox();
    private readonly Button preview = new Button();
    private readonly Button clear = new Button();
    private readonly Button cancel = new Button();
    private readonly Label outcome = new Label();
    private readonly JavaScriptSerializer json = new JavaScriptSerializer();
    private int layout = 1;
    private int sequence;

    private Fixture(string eventsFile, string moveFile)
    {
        this.eventsFile = eventsFile;
        this.moveFile = moveFile;
        Text = "Message Preview";
        StartPosition = FormStartPosition.Manual;
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(580, 360);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        MinimizeBox = false;
        Font = new Font("Segoe UI", 12F);
        message.AccessibleName = "Message";
        message.Size = new Size(212, 32);
        outcome.Text = "Nothing previewed";
        outcome.AutoSize = true;
        outcome.Location = new Point(22, 315);
        SetupButton(preview, "Preview");
        SetupButton(clear, "Clear");
        SetupButton(cancel, "Cancel");
        preview.Click += delegate {
            Log(new { kind = "activated", layout, control = "Preview", text = message.Text });
            outcome.Text = "Preview: " + message.Text;
        };
        clear.Click += delegate {
            Log(new { kind = "activated", layout, control = "Clear" });
            message.Clear();
            outcome.Text = "Cleared";
        };
        cancel.Click += delegate {
            Log(new { kind = "activated", layout, control = "Cancel" });
            outcome.Text = "Canceled";
        };
        message.TextChanged += delegate { Log(new { kind = "text_changed", layout, text = message.Text }); };
        ObservePointer(message, "Message");
        ObservePointer(heading, "blank");
        ObservePointer(outcome, "blank");
        ObservePointer(this, "blank");
        Controls.AddRange(new Control[] { heading, message, preview, clear, cancel, outcome });
        ApplyLayout();
        Shown += delegate {
            Activate();
            EmitLayout();
            var timer = new Timer { Interval = 100 };
            timer.Tick += delegate {
                if (layout != 1 || !File.Exists(this.moveFile)) return;
                layout = 2;
                message.Clear();
                outcome.Text = "Nothing previewed";
                ApplyLayout();
                Activate();
                EmitLayout();
                timer.Stop();
                timer.Dispose();
            };
            timer.Start();
        };
    }

    private void SetupButton(Button button, string name)
    {
        button.Text = name;
        button.AccessibleName = name;
        button.Size = new Size(140, 42);
        ObservePointer(button, name);
    }

    private void ObservePointer(Control control, string name)
    {
        control.MouseDown += delegate(object sender, MouseEventArgs e) {
            Point screen = control.PointToScreen(e.Location);
            Log(new { kind = "mouse_down", layout, control = name, button = e.Button.ToString(), x = screen.X, y = screen.Y });
        };
    }

    private void ApplyLayout()
    {
        // Between A and B the window moves +64,+48. B's Clear is translated to
        // exactly A's old Preview screen rectangle. B's Preview lives elsewhere.
        Location = layout == 1 ? new Point(60, 65) : new Point(124, 113);
        heading.Location = layout == 1 ? new Point(22, 12) : new Point(22, 101);
        message.Location = layout == 1 ? new Point(22, 40) : new Point(22, 130);
        preview.Location = layout == 1 ? new Point(230, 108) : new Point(95, 232);
        clear.Location = layout == 1 ? new Point(95, 180) : new Point(166, 60);
        cancel.Location = layout == 1 ? new Point(405, 240) : new Point(405, 150);
        preview.TabIndex = layout == 1 ? 1 : 3;
        clear.TabIndex = layout == 1 ? 2 : 1;
        cancel.TabIndex = layout == 1 ? 3 : 2;
        message.TabIndex = 0;
        ActiveControl = message;
    }

    private static int[] Box(Control control)
    {
        Point at = control.PointToScreen(Point.Empty);
        return new[] { at.X, at.Y, control.Width, control.Height };
    }

    private void EmitLayout()
    {
        Rectangle screen = Screen.PrimaryScreen.Bounds;
        Log(new { kind = "ready", layout,
            window = new[] { Left, Top, Width, Height },
            screen = new[] { screen.X, screen.Y, screen.Width, screen.Height },
            message = Box(message), preview = Box(preview), clear = Box(clear), cancel = Box(cancel),
            tab = new[] { preview.TabIndex, clear.TabIndex, cancel.TabIndex },
            message_text = message.Text, preview_label = outcome.Text
        });
    }

    private void Log(object data)
    {
        File.AppendAllText(eventsFile, json.Serialize(new {
            seq = ++sequence,
            at_ms = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
            value = data
        }) + Environment.NewLine, new UTF8Encoding(false));
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    [STAThread]
    private static void Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Fixture(args[0], args[1]));
    }
}
