//! The backend as a launchd job. The job is written at every start, because it needs full paths and
//! the app can be in any folder.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use plist::{Dictionary, Value};

const LABEL: &str = "app.labratox.edgedashboard.backend";
const LAUNCHER: &str = "Helpers/Edge Dash Backend.app/Contents/MacOS/edge-dash";

/// Added after the folders of the login shell.
const DEFAULT_FOLDERS: [&str; 6] = [
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
];

const BOOTSTRAP_ATTEMPTS: u32 = 10;
const BOOTSTRAP_DELAY: Duration = Duration::from_millis(300);

/// Whether launchd still has the job of an app in another folder, for example after a move.
pub fn is_from_other_app(contents: &Path) -> Result<bool, String> {
    Ok(find_loaded_program()?.is_some_and(|program| program != contents.join(LAUNCHER)))
}

/// Does nothing if the backend already runs.
pub fn start(contents: &Path) -> Result<(), String> {
    if find_loaded_program()?.is_none() {
        bootstrap(contents)?;
    }
    crate::run_to_end(Command::new("launchctl").args(["kickstart", &get_service()?]))
}

pub fn stop() -> Result<(), String> {
    // Fails when the job is not loaded.
    let _ = Command::new("launchctl")
        .args(["bootout", &get_service()?])
        .output();
    Ok(())
}

fn bootstrap(contents: &Path) -> Result<(), String> {
    let home = get_home()?;
    let folder = home.join("Library/Application Support/app.labratox.edgedashboard");
    let job_file = folder.join(format!("{LABEL}.plist"));
    std::fs::create_dir_all(&folder).map_err(|error| error.to_string())?;
    create_job(contents, &home, &get_search_path(&home))
        .to_file_xml(&job_file)
        .map_err(|error| error.to_string())?;

    let domain = get_domain()?;
    // launchd refuses the job for a moment after it stopped an old one.
    for _ in 1..BOOTSTRAP_ATTEMPTS {
        let bootstrapped = crate::run_to_end(
            Command::new("launchctl")
                .args(["bootstrap", &domain])
                .arg(&job_file),
        );
        if bootstrapped.is_ok() || find_loaded_program()?.is_some() {
            return Ok(());
        }
        std::thread::sleep(BOOTSTRAP_DELAY);
    }
    crate::run_to_end(
        Command::new("launchctl")
            .args(["bootstrap", &domain])
            .arg(&job_file),
    )
}

fn create_job(contents: &Path, home: &Path, search_path: &str) -> Value {
    let to_value = |path: PathBuf| Value::String(path.to_string_lossy().into_owned());
    let mut environment = Dictionary::new();
    environment.insert("PATH".into(), search_path.into());
    let mut job = Dictionary::new();
    job.insert("Label".into(), LABEL.into());
    job.insert(
        "ProgramArguments".into(),
        Value::Array(vec![to_value(contents.join(LAUNCHER))]),
    );
    job.insert(
        "StandardErrorPath".into(),
        to_value(home.join("Library/Logs/edge-dashboard.log")),
    );
    job.insert(
        "EnvironmentVariables".into(),
        Value::Dictionary(environment),
    );
    Value::Dictionary(job)
}

/// The folders for programs that quick actions and plugins start. launchd has only the system's
/// folders, so the login shell is asked for the user's.
fn get_search_path(home: &Path) -> String {
    let shell = std::env::var_os("SHELL").unwrap_or_else(|| "/bin/zsh".into());
    let shell_path = Command::new(shell)
        .args(["-l", "-c", "/usr/bin/printenv PATH"])
        .stdin(Stdio::null())
        .output()
        .map(|output| String::from_utf8_lossy(&output.stdout).into_owned())
        .unwrap_or_default();
    // A login script can print text of its own before it.
    merge_search_path(shell_path.lines().last().unwrap_or_default(), home)
}

fn merge_search_path(shell_path: &str, home: &Path) -> String {
    let local = home.join(".local/bin").to_string_lossy().into_owned();
    let mut folders: Vec<&str> = Vec::new();
    for folder in shell_path
        .split(':')
        .chain([local.as_str()])
        .chain(DEFAULT_FOLDERS)
    {
        if folder.starts_with('/') && !folders.contains(&folder) {
            folders.push(folder);
        }
    }
    folders.join(":")
}

fn find_loaded_program() -> Result<Option<PathBuf>, String> {
    let output = Command::new("launchctl")
        .args(["print", &get_service()?])
        .output()
        .map_err(|error| format!("launchctl could not be run: {error}"))?;
    Ok(parse_program(&String::from_utf8_lossy(&output.stdout)))
}

fn parse_program(job_description: &str) -> Option<PathBuf> {
    job_description
        .lines()
        .find_map(|line| line.trim().strip_prefix("program = "))
        .map(PathBuf::from)
}

fn get_service() -> Result<String, String> {
    Ok(format!("{}/{LABEL}", get_domain()?))
}

fn get_domain() -> Result<String, String> {
    let user_id = std::fs::metadata(get_home()?)
        .map_err(|error| error.to_string())?
        .uid();
    Ok(format!("gui/{user_id}"))
}

fn get_home() -> Result<PathBuf, String> {
    std::env::var_os("HOME")
        .map(PathBuf::from)
        .ok_or_else(|| "HOME is not set".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn job_starts_the_launcher_of_the_app_it_is_written_for() {
        let job = create_job(
            Path::new("/Volumes/My Disk/EdgeDash.app/Contents"),
            Path::new("/Users/someone"),
            "/usr/bin",
        );
        let job = job.as_dictionary().unwrap();
        assert_eq!(
            job["ProgramArguments"].as_array().unwrap()[0].as_string(),
            Some("/Volumes/My Disk/EdgeDash.app/Contents/Helpers/Edge Dash Backend.app/Contents/MacOS/edge-dash")
        );
        assert_eq!(
            job["StandardErrorPath"].as_string(),
            Some("/Users/someone/Library/Logs/edge-dashboard.log")
        );
    }

    #[test]
    fn search_path_keeps_the_shells_order_and_adds_what_is_missing() {
        assert_eq!(
            merge_search_path("/nix/bin:/usr/bin:/nix/bin", Path::new("/Users/someone")),
            "/nix/bin:/usr/bin:/Users/someone/.local/bin:/opt/homebrew/bin:/usr/local/bin:/bin:/usr/sbin:/sbin"
        );
    }

    #[test]
    fn search_path_without_an_answer_of_the_shell_has_the_defaults() {
        assert!(merge_search_path("", Path::new("/Users/someone"))
            .starts_with("/Users/someone/.local/bin:/opt/homebrew/bin"));
    }

    #[test]
    fn program_is_read_from_the_description_of_a_job() {
        let description = "gui/501/x = {\n\tstate = running\n\n\tprogram = /A b/edge-dash\n}\n";
        assert_eq!(
            parse_program(description),
            Some(PathBuf::from("/A b/edge-dash"))
        );
        assert_eq!(parse_program(""), None);
    }
}
