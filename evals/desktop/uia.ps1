<#
Reading and writing a window's text through UI Automation, from a program that is not
the product.

The harness needs a second reader: if the checker used Drishti's own accessibility code,
a bug in that code would make the checker and the thing it is checking wrong together.
This asks the operating system directly, through .NET's UIAutomationClient, and prints
one line of JSON. It is called by `check.py` for the two UIA checkers and by `run.py`
for the setup that puts text into a field before a task starts.

Modes
  value   the first element in the window that supports ValuePattern: its Value.
  any     every descendant's Name and Value, looking for -Text. Reports found, where and
          how many elements were read, so a zero is distinguishable from a miss.
  type    put -Text into the first element that supports ValuePattern. SetValue first;
          focus plus SendKeys when the field refuses a programmatic set.

Nothing here writes anything except, in `type` mode, the text the harness asked for into
the field it names. A window that is not found is an answer, not a crash: the JSON says so
and the caller turns it into a failure sentence.
#>
param(
    [string]$Window = "",
    [string]$Mode = "value",
    [string]$Text = "",
    [switch]$Json
)

$ErrorActionPreference = "Stop"

function Answer($payload) {
    $payload | ConvertTo-Json -Compress
    exit 0
}

try {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
} catch {
    Answer @{ error = "this PowerShell has no UI Automation client: $($_.Exception.Message)" }
}

$automation = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
$everything = [System.Windows.Automation.Condition]::TrueCondition

if (-not $Window) {
    Answer @{ error = "no window name was given" }
}

# The window itself. Matched on the visible title, case-insensitively, so "Notepad"
# finds "Untitled - Notepad" and a document name in front of it does not matter.
$target = $null
$seen = @()
try {
    $top = $automation::RootElement.FindAll($scope::Children, $everything)
} catch {
    Answer @{ error = "the desktop could not be read: $($_.Exception.Message)" }
}
foreach ($element in $top) {
    $name = ""
    try { $name = [string]$element.Current.Name } catch { $name = "" }
    if ($name) { $seen += $name }
    if ($name -and $name.ToLower().Contains($Window.ToLower())) {
        $target = $element
        break
    }
}
if ($null -eq $target) {
    Answer @{ error = "no window whose title contains '$Window' (titles seen: $($seen -join ' | '))" }
}

$valueCondition = New-Object System.Windows.Automation.PropertyCondition(
    $automation::IsValuePatternAvailableProperty, $true)
$field = $target.FindFirst($scope::Descendants, $valueCondition)

if ($Mode -eq "value") {
    if ($null -eq $field) {
        Answer @{ error = "no text field in a window whose title contains '$Window'" }
    }
    try {
        $pattern = $field.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        Answer @{ value = [string]$pattern.Current.Value; how = "value"; id = [string]$field.Current.AutomationId }
    } catch {
        Answer @{ error = "the field in '$Window' would not be read: $($_.Exception.Message)" }
    }
}

if ($Mode -eq "any") {
    if (-not $Text) {
        Answer @{ error = "no text to look for" }
    }
    $needle = $Text.ToLower()
    $read = 0
    $found = $false
    $where = ""
    try {
        $all = $target.FindAll($scope::Descendants, $everything)
    } catch {
        Answer @{ error = "the elements of '$Window' could not be read: $($_.Exception.Message)" }
    }
    foreach ($element in $all) {
        $read++
        $name = ""
        try { $name = [string]$element.Current.Name } catch { $name = "" }
        if ($name -and $name.ToLower().Contains($needle)) {
            $found = $true
            $where = "the name of a $($element.Current.ControlType.ProgrammaticName)"
            break
        }
        try {
            if ($element.Current.IsValuePatternAvailable) {
                $value = [string]$element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
                if ($value -and $value.ToLower().Contains($needle)) {
                    $found = $true
                    $where = "the value of a $($element.Current.ControlType.ProgrammaticName)"
                    break
                }
            }
        } catch {
            # An element that will not be read is skipped: the count says how many were.
        }
    }
    Answer @{ found = $found; where = $where; read = $read }
}

if ($Mode -eq "type") {
    if ($null -eq $field) {
        Answer @{ error = "no text field in a window whose title contains '$Window'" }
    }
    try {
        $pattern = $field.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $pattern.SetValue($Text)
        Answer @{ typed = $true; how = "value"; value = [string]$pattern.Current.Value }
    } catch {
        try {
            Add-Type -AssemblyName System.Windows.Forms
            $field.SetFocus()
            [System.Windows.Forms.SendKeys]::SendWait($Text)
            Answer @{ typed = $true; how = "keys" }
        } catch {
            Answer @{ error = "the field in '$Window' would not take text: $($_.Exception.Message)" }
        }
    }
}

Answer @{ error = "no such mode '$Mode'" }
