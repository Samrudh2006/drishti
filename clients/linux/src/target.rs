//! `--private NAME` to one running app instance, as a pid and a start time.
//!
//! Private mode binds capture and input to an *instance*, not to a name: the
//! pair (pid, start time) is what stops a recycled pid from quietly becoming a
//! different program halfway through a session. This module is the step
//! between what the user typed and that pair, and it is pure - the caller
//! supplies the candidates - so the rule is testable without an X server or an
//! accessibility bus.
//!
//! A candidate is one instance with every name it answers to: the process name
//! (/proc/PID/comm), the executable's file name, the X11 WM_CLASS, the AT-SPI
//! application name. The same instance can arrive more than once, because a
//! window list and an accessibility tree are walked separately, which is what
//! `merge` is for.
//!
//! The answer is one instance or an error. Two Firefox windows are two
//! instances and the user has to say which one; taking the first would be the
//! client guessing at the only thing in this flow it must not guess.

use freefall_client_core::privacy::TargetBinding;

#[derive(Debug, Clone, PartialEq)]
pub struct Candidate {
    pub binding: TargetBinding,
    pub names: Vec<String>,
}

/// What the user asked for: one process by number, or a name to look up.
#[derive(Debug, PartialEq)]
enum Query<'a> {
    Pid(u32),
    Name(&'a str),
}

fn parse(query: &str) -> Result<Query<'_>, String> {
    let asked = query.trim();
    if asked.is_empty() {
        return Err("--private needs an app name".into());
    }
    match asked.strip_prefix("pid:") {
        Some(number) => number
            .parse()
            .map(Query::Pid)
            .map_err(|_| "pid:N needs a number".to_string()),
        None => Ok(Query::Name(asked)),
    }
}

impl Candidate {
    /// Whole-name, case-insensitive: "fire" must not select "firefox", and
    /// "GEdit" must select the instance whose process name is "gedit".
    fn answers_to(&self, name: &str) -> bool {
        self.names
            .iter()
            .any(|candidate| candidate.trim().to_lowercase() == name)
    }
}

/// The one instance the user named, or why there is not exactly one.
pub fn resolve(query: &str, candidates: &[Candidate]) -> Result<TargetBinding, String> {
    let asked = query.trim();
    let mut hits: Vec<TargetBinding> = match parse(query)? {
        Query::Pid(pid) => candidates
            .iter()
            .filter(|c| c.binding.pid == pid)
            .map(|c| c.binding)
            .collect(),
        Query::Name(name) => {
            let name = name.to_lowercase();
            candidates
                .iter()
                .filter(|c| c.answers_to(&name))
                .map(|c| c.binding)
                .collect()
        }
    };
    hits.sort_by_key(|b| (b.pid, b.start_time));
    hits.dedup();
    match hits.as_slice() {
        [one] => Ok(*one),
        [] => Err(format!(
            "--private {asked}: no app with a window or accessibility tree has that name"
        )),
        several => Err(format!(
            "--private {asked}: {} running instances; pick one with --private pid:N ({})",
            several.len(),
            several.iter().map(|b| b.pid.to_string()).collect::<Vec<_>>().join(", ")
        )),
    }
}

/// Candidates of the same instance become one, keeping every name they brought.
///
/// Stable on (pid, start time), so the first walk to see an instance decides
/// where it sits and the names keep the order they were found in - which is the
/// order a person reads them in a message.
pub fn merge(mut list: Vec<Candidate>) -> Vec<Candidate> {
    list.sort_by_key(|c| (c.binding.pid, c.binding.start_time));
    list.dedup_by(|later, kept| {
        if kept.binding != later.binding {
            return false;
        }
        for name in later.names.drain(..) {
            if !kept.names.contains(&name) {
                kept.names.push(name);
            }
        }
        true
    });
    list
}

#[cfg(test)]
mod tests {
    use super::*;

    fn c(pid: u32, names: &[&str]) -> Candidate {
        Candidate {
            binding: TargetBinding {
                pid,
                start_time: pid as u64 * 10,
            },
            names: names.iter().map(|s| s.to_string()).collect(),
        }
    }

    #[test]
    fn one_instance_and_its_names_are_merged() {
        let list = merge(vec![
            c(10, &["gedit"]),
            c(10, &["org.gnome.gedit", "gedit"]),
            c(20, &["firefox"]),
            c(30, &["firefox"]),
        ]);
        assert_eq!(list.len(), 3, "two walks over one instance are one instance");
        assert_eq!(list[0].names, vec!["gedit", "org.gnome.gedit"]);
        assert_eq!(list[1].binding.pid, 20);
        assert_eq!(list[2].binding.pid, 30);
    }

    #[test]
    fn a_name_resolves_to_one_instance() {
        let list = merge(vec![
            c(10, &["gedit"]),
            c(10, &["org.gnome.gedit"]),
            c(20, &["firefox"]),
        ]);
        assert_eq!(
            resolve("GEdit", &list),
            Ok(TargetBinding {
                pid: 10,
                start_time: 100
            })
        );
        assert_eq!(resolve("org.gnome.gedit", &list).unwrap().pid, 10);
        assert_eq!(resolve("  firefox  ", &list).unwrap().pid, 20);
    }

    #[test]
    fn a_name_that_matches_two_instances_is_refused_by_number() {
        let list = merge(vec![c(20, &["firefox"]), c(30, &["firefox"])]);
        let err = resolve("firefox", &list).unwrap_err();
        assert!(err.contains("2 running instances"), "{err}");
        assert!(err.contains("20, 30"), "the message lists the pids to pick from: {err}");
        assert_eq!(resolve("pid:30", &list).unwrap().pid, 30);
    }

    #[test]
    fn a_name_is_matched_whole() {
        let list = merge(vec![c(20, &["firefox"])]);
        assert!(resolve("fire", &list).is_err(), "a prefix is not a name");
        assert!(resolve("firefoxes", &list).is_err());
    }

    #[test]
    fn a_pid_that_is_missing_or_not_a_number_is_refused() {
        let list = merge(vec![c(20, &["firefox"])]);
        assert!(resolve("pid:99", &list).is_err());
        assert_eq!(resolve("pid:x", &list).unwrap_err(), "pid:N needs a number");
        assert_eq!(resolve(" ", &list).unwrap_err(), "--private needs an app name");
    }
}
