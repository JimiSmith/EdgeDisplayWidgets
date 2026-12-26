// Starts a part of Edge Dash as the child of an app, so macOS gives permissions to that app and not
// to Python or a terminal. The program and its arguments are fixed when the app is built, because
// everything that runs below this process shares the permissions.

#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>

extern char **environ;

static volatile sig_atomic_t kiosk_pid = 0;

static void forward_signal(int signal_number) {
    if (kiosk_pid > 0) kill(kiosk_pid, signal_number);
}

// Variables such as PYTHONPATH or DYLD_INSERT_LIBRARIES could load other code into the kiosk.
static int is_allowed(const char *variable) {
    static const char *const prefixes[] = {"HOME=", "USER=", "LOGNAME=", "PATH=", "TMPDIR=",
                                           "LANG=", "LC_",   "EDGE_",    "XDG_"};
    for (size_t i = 0; i < sizeof prefixes / sizeof *prefixes; i++)
        if (strncmp(variable, prefixes[i], strlen(prefixes[i])) == 0) return 1;
    return 0;
}

int main(void) {
    size_t variable_count = 0;
    while (environ[variable_count]) variable_count++;
    char **environment = calloc(variable_count + 2, sizeof *environment);
    if (!environment) return 1;
    size_t kept_count = 0;
    environment[kept_count++] = "EDGE_KIOSK_APP=1";
    for (size_t i = 0; i < variable_count; i++)
        if (is_allowed(environ[i])) environment[kept_count++] = environ[i];

    sigset_t forwarded, previous;
    sigemptyset(&forwarded);
    sigaddset(&forwarded, SIGTERM);
    sigaddset(&forwarded, SIGINT);
    sigprocmask(SIG_BLOCK, &forwarded, &previous);
    signal(SIGTERM, forward_signal);
    signal(SIGINT, forward_signal);

    // The child must not inherit the blocked signals.
    posix_spawnattr_t attributes;
    posix_spawnattr_init(&attributes);
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSIGMASK);
    posix_spawnattr_setsigmask(&attributes, &previous);

    char *arguments[] = {LAUNCHER_PYTHON, "-I", "-B", "-u", LAUNCHER_TARGET, NULL};
    pid_t child;
    int error = posix_spawn(&child, LAUNCHER_PYTHON, NULL, &attributes, arguments, environment);
    if (error) {
        fprintf(stderr, "Edge Dash: cannot start %s: %s\n", LAUNCHER_PYTHON, strerror(error));
        return 1;
    }
    kiosk_pid = child;
    sigprocmask(SIG_SETMASK, &previous, NULL);

    int status;
    while (waitpid(child, &status, 0) < 0) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
