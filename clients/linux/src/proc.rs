//! Process identity on Linux: a pid plus its start time from /proc, so a
//! reused pid never passes as the bound target.

use drishti_client_core::privacy::{Liveness, ProcessProbe};

/// Field 22 (starttime, clock ticks since boot) of /proc/<pid>/stat. The
/// command name (field 2) is in parentheses and may hold spaces or ')', so
/// parse after the last ')'.
pub fn start_time_from_stat(stat: &str) -> Option<u64> {
    let rest = &stat[stat.rfind(')')? + 1..];
    // rest starts at field 3 (state); starttime is field 22, so index 19 here.
    rest.split_whitespace().nth(19)?.parse().ok()
}

/// The executable a pid is running, from `/proc/<pid>/exe`.
///
/// A path, not a name: the client matches its last component, because the brain
/// sends names and the kernel reports where the binary lives. A process whose
/// entry this client may not read, or one that has exited, answers None and so
/// is not blacked out - the same rule as Windows, where a window whose owner
/// cannot be read is left alone rather than guessed at.
pub fn exe_path(pid: u32) -> Option<String> {
    let path = std::fs::read_link(format!("/proc/{pid}/exe")).ok()?;
    Some(path.to_string_lossy().into_owned())
}

/// Field 3 (state) of /proc/<pid>/stat: 'R' running, 'S' sleeping, 'Z' a
/// zombie waiting to be reaped, 'X' dead. Parsed the same way as the start
/// time, after the last ')'.
pub fn state_from_stat(stat: &str) -> Option<char> {
    let rest = &stat[stat.rfind(')')? + 1..];
    rest.split_whitespace().next()?.chars().next()
}

/// What /proc says about a pid, with the four cases kept apart.
///
/// `start_time` returning None said one thing and meant four: no such pid, an
/// exited process, a process this client may not read (hidepid, a different
/// user's /proc entry), and a platform that cannot tell. A protected process
/// is still on screen, so calling it "closed" is the client being wrong about
/// what a person can see.
pub fn liveness(pid: u32) -> Liveness {
    if !cfg!(target_os = "linux") || pid == 0 {
        return if pid == 0 { Liveness::Gone } else { Liveness::Unknown };
    }
    match std::fs::read_to_string(format!("/proc/{pid}/stat")) {
        Ok(stat) => classify(&stat),
        // The entry is gone the moment the process is reaped; that is the one
        // error that means "no process has this pid". Permission denied means
        // the opposite - it is there and we may not look - and anything else
        // is the platform not answering.
        Err(e) => match e.kind() {
            std::io::ErrorKind::NotFound => Liveness::Gone,
            std::io::ErrorKind::PermissionDenied => Liveness::Denied,
            _ => Liveness::Unknown,
        },
    }
}

/// The decision `liveness` makes once it has a stat line, split out so the
/// states can be tested without arranging a zombie.
fn classify(stat: &str) -> Liveness {
    match state_from_stat(stat) {
        // A zombie has exited and is waiting to be reaped; its start time is
        // still readable, so reading it would report a dead process as live.
        Some('Z') | Some('X') | Some('x') => Liveness::Exited,
        Some(_) => match start_time_from_stat(stat) {
            Some(t) => Liveness::Running(t),
            None => Liveness::Unknown,
        },
        None => Liveness::Unknown,
    }
}

/// Reads /proc on Linux; on other systems it knows no process.
pub struct ProcProbe;

impl ProcessProbe for ProcProbe {
    fn start_time(&self, pid: u32) -> Option<u64> {
        if cfg!(target_os = "linux") {
            std::fs::read_to_string(format!("/proc/{pid}/stat"))
                .ok()
                .as_deref()
                .and_then(start_time_from_stat)
        } else {
            None
        }
    }

    /// The Linux answer: the floor in the trait says Unknown for everything it
    /// cannot prove running, and /proc can tell the cases apart.
    fn liveness(&self, pid: u32) -> Liveness {
        liveness(pid)
    }
}

/// The names a process answers to for `--private`: /proc/PID/comm and the
/// file name of /proc/PID/exe. Empty off Linux.
pub fn names(pid: u32) -> Vec<String> {
    let mut out = Vec::new();
    if !cfg!(target_os = "linux") {
        return out;
    }
    if let Ok(comm) = std::fs::read_to_string(format!("/proc/{pid}/comm")) {
        out.push(comm.trim().to_string());
    }
    if let Ok(exe) = std::fs::read_link(format!("/proc/{pid}/exe"))
        && let Some(name) = exe_name(&exe.to_string_lossy())
        && !out.contains(&name)
    {
        out.push(name);
    }
    out.retain(|n| !n.is_empty());
    out
}

/// File name of an executable path; drops the " (deleted)" suffix /proc adds.
pub fn exe_name(path: &str) -> Option<String> {
    let path = path.strip_suffix(" (deleted)").unwrap_or(path);
    path.rsplit('/').next().filter(|n| !n.is_empty()).map(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exe_names() {
        assert_eq!(exe_name("/usr/bin/gedit"), Some("gedit".into()));
        assert_eq!(exe_name("/opt/app/bin/app (deleted)"), Some("app".into()));
        assert_eq!(exe_name("/"), None);
    }

    #[test]
    fn parses_start_time_even_with_odd_command_names() {
        let stat = "4242 (my app) (x)) S 1 4242 4242 0 -1 4194560 1000 0 0 0 12 3 0 0 20 0 4 0 987654 123456789 2000";
        assert_eq!(start_time_from_stat(stat), Some(987654));
        assert_eq!(start_time_from_stat("garbage"), None);
        assert_eq!(start_time_from_stat("1 (x) S 1 2"), None);
    }

    #[test]
    fn reads_the_state_even_with_odd_command_names() {
        let running = "4242 (my app) (x)) S 1 4242 4242 0 -1 4194560 1000 0 0 0 12 3 0 0 20 0 4 0 987654 123456789 2000";
        assert_eq!(state_from_stat(running), Some('S'));
        assert_eq!(state_from_stat("7 (a) (b)) Z 1 7"), Some('Z'));
        assert_eq!(state_from_stat("garbage"), None);
    }

    #[test]
    fn a_zombie_is_exited_not_running() {
        // A reaped-but-unwaited process keeps its start time, so a probe that
        // only read that field would call a dead process live.
        let zombie = "4242 (my app) Z 1 4242 4242 0 -1 4194560 1000 0 0 0 12 3 0 0 20 0 4 0 987654 123456789 2000";
        assert_eq!(classify(zombie), Liveness::Exited);
        let dead = "4242 (my app) X 1 4242 4242 0 -1 4194560 1000 0 0 0 12 3 0 0 20 0 4 0 987654 123456789 2000";
        assert_eq!(classify(dead), Liveness::Exited);
        let live = "4242 (my app) S 1 4242 4242 0 -1 4194560 1000 0 0 0 12 3 0 0 20 0 4 0 987654 123456789 2000";
        assert_eq!(classify(live), Liveness::Running(987654));
    }

    #[test]
    fn our_own_child_is_running_then_gone() {
        let mut child = std::process::Command::new("sleep")
            .arg("30")
            .spawn()
            .expect("spawn sleep");
        let pid = child.id();
        let seen = liveness(pid);
        assert!(matches!(seen, Liveness::Running(_)), "live child read as {seen:?}");
        assert_eq!(seen, Liveness::Running(start_time_from_stat(&std::fs::read_to_string(format!("/proc/{pid}/stat")).expect("stat")).expect("start time")));
        let _ = child.kill();
        let _ = child.wait();
        assert_eq!(liveness(pid), Liveness::Gone, "a reaped pid is gone");
        assert_eq!(liveness(u32::MAX), Liveness::Gone);
    }

    #[test]
    fn an_unwaited_child_is_exited() {
        let mut child = std::process::Command::new("true").spawn().expect("spawn true");
        let pid = child.id();
        let mut seen = Liveness::Unknown;
        for _ in 0..200 {
            seen = liveness(pid);
            if seen == Liveness::Exited {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        assert_eq!(seen, Liveness::Exited, "an exited, unreaped child is Exited, not Running or Gone");
        let _ = child.wait();
    }
}
