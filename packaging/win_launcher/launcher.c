/* Native Windows 11 64-bit GUI launcher for MediaDownloader.
 * Resolves its own folder, configures MEDIADOWNLOADER_HOME and PATH,
 * and launches bundled python\pythonw.exe launch_win.pyw with zero console window.
 */

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <wchar.h>
#include <stdlib.h>

static int file_exists_w(const wchar_t *path) {
    DWORD attrs = GetFileAttributesW(path);
    return (attrs != INVALID_FILE_ATTRIBUTES) && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

static void prepend_path_env(const wchar_t *bin_dir) {
    DWORD needed = GetEnvironmentVariableW(L"PATH", NULL, 0);
    size_t bin_len = wcslen(bin_dir);
    size_t total = bin_len + 2 + (needed > 0 ? needed : 1);
    wchar_t *buf = (wchar_t *)calloc(total, sizeof(wchar_t));
    if (!buf) {
        return;
    }
    wcscpy(buf, bin_dir);
    if (needed > 1) {
        wcscat(buf, L";");
        GetEnvironmentVariableW(L"PATH", buf + bin_len + 1, needed);
    }
    SetEnvironmentVariableW(L"PATH", buf);
    free(buf);
}

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, LPWSTR lpCmdLine, int nCmdShow) {
    (void)hInstance;
    (void)hPrevInstance;
    (void)nCmdShow;

    wchar_t exe_path[32768];
    DWORD len = GetModuleFileNameW(NULL, exe_path, 32767);
    if (len == 0 || len >= 32767) {
        MessageBoxW(NULL, L"Failed to determine MediaDownloader executable path.", L"MediaDownloader", MB_OK | MB_ICONERROR);
        return 1;
    }
    exe_path[len] = L'\0';

    /* Strip filename to obtain installation directory */
    wchar_t *last_slash = wcsrchr(exe_path, L'\\');
    if (!last_slash) {
        last_slash = wcsrchr(exe_path, L'/');
    }
    if (!last_slash) {
        return 1;
    }
    *last_slash = L'\0';
    const wchar_t *app_dir = exe_path;

    size_t dir_len = wcslen(app_dir);
    wchar_t *pyw_path = (wchar_t *)calloc(dir_len + 64, sizeof(wchar_t));
    wchar_t *script_path = (wchar_t *)calloc(dir_len + 64, sizeof(wchar_t));
    wchar_t *bin_dir = (wchar_t *)calloc(dir_len + 32, sizeof(wchar_t));
    if (!pyw_path || !script_path || !bin_dir) {
        return 1;
    }

    swprintf(pyw_path, dir_len + 64, L"%ls\\python\\pythonw.exe", app_dir);
    swprintf(script_path, dir_len + 64, L"%ls\\launch_win.pyw", app_dir);
    swprintf(bin_dir, dir_len + 32, L"%ls\\bin", app_dir);

    if (!file_exists_w(pyw_path) || !file_exists_w(script_path)) {
        MessageBoxW(
            NULL,
            L"Could not find bundled Python runtime (python\\pythonw.exe).\n\n"
            L"Please extract the entire MediaDownloader ZIP archive before running MediaDownloader.exe.",
            L"MediaDownloader",
            MB_OK | MB_ICONERROR
        );
        free(pyw_path);
        free(script_path);
        free(bin_dir);
        return 1;
    }

    SetEnvironmentVariableW(L"MEDIADOWNLOADER_HOME", app_dir);
    prepend_path_env(bin_dir);

    size_t extra_len = (lpCmdLine && lpCmdLine[0] != L'\0') ? wcslen(lpCmdLine) : 0;
    size_t cmd_cap = wcslen(pyw_path) + wcslen(script_path) + extra_len + 16;
    wchar_t *cmd_line = (wchar_t *)calloc(cmd_cap, sizeof(wchar_t));
    if (!cmd_line) {
        free(pyw_path);
        free(script_path);
        free(bin_dir);
        return 1;
    }

    if (extra_len > 0) {
        swprintf(cmd_line, cmd_cap, L"\"%ls\" \"%ls\" %ls", pyw_path, script_path, lpCmdLine);
    } else {
        swprintf(cmd_line, cmd_cap, L"\"%ls\" \"%ls\"", pyw_path, script_path);
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);

    BOOL ok = CreateProcessW(
        pyw_path,
        cmd_line,
        NULL,
        NULL,
        FALSE,
        CREATE_NO_WINDOW,
        NULL,
        app_dir,
        &si,
        &pi
    );

    if (!ok) {
        MessageBoxW(NULL, L"Failed to launch MediaDownloader.", L"MediaDownloader", MB_OK | MB_ICONERROR);
        free(cmd_line);
        free(pyw_path);
        free(script_path);
        free(bin_dir);
        return 1;
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    free(cmd_line);
    free(pyw_path);
    free(script_path);
    free(bin_dir);
    return 0;
}
