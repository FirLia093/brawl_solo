#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <sddl.h>
#include <userenv.h>

#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <string>
#include <thread>
#include <vector>

#pragma comment(lib, "Ws2_32.lib")
#pragma comment(lib, "Userenv.lib")
#pragma comment(lib, "Advapi32.lib")
#pragma comment(lib, "Ole32.lib")

static std::wstring wide(const std::string& text) {
    int size = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(), int(text.size()), nullptr, 0);
    std::wstring result(size, L'\0');
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(), int(text.size()), result.data(), size);
    return result;
}

static int open_file(const std::wstring& path, bool write = false) {
    HANDLE file = CreateFileW(path.c_str(), write ? GENERIC_WRITE : GENERIC_READ, FILE_SHARE_READ,
                              nullptr, write ? CREATE_NEW : OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return GetLastError();
    if (write) {
        DWORD written;
        const char marker[] = "ephemeral";
        WriteFile(file, marker, sizeof(marker), &written, nullptr);
    }
    CloseHandle(file);
    return 0;
}

static std::string profile_marker(int& error) {
    HANDLE token;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) {
        error = GetLastError();
        return {};
    }
    DWORD size = 0;
    GetTokenInformation(token, TokenAppContainerSid, nullptr, 0, &size);
    std::vector<char> data(size);
    BOOL ok = GetTokenInformation(token, TokenAppContainerSid, data.data(), size, &size);
    CloseHandle(token);
    if (!ok) { error = GetLastError(); return {}; }
    auto info = reinterpret_cast<TOKEN_APPCONTAINER_INFORMATION*>(data.data());
    LPWSTR sid = nullptr, folder = nullptr;
    if (!ConvertSidToStringSidW(info->TokenAppContainer, &sid)) { error = GetLastError(); return {}; }
    HRESULT hr = GetAppContainerFolderPath(sid, &folder);
    LocalFree(sid);
    if (FAILED(hr)) { error = hr; return {}; }
    std::wstring root(folder);
    CoTaskMemFree(folder);
    std::wstring path = root + L"\\brawl-probe.marker";
    wchar_t temp[MAX_PATH];
    if (GetTempPathW(MAX_PATH, temp) && std::wstring(temp).find(root) == 0)
        path = std::wstring(temp) + L"brawl-probe.marker";
    error = open_file(path, true);
    size = WideCharToMultiByte(CP_UTF8, 0, path.data(), int(path.size()), nullptr, 0, nullptr, nullptr);
    std::string text(size, '\0');
    WideCharToMultiByte(CP_UTF8, 0, path.data(), int(path.size()), text.data(), size, nullptr, nullptr);
    return text;
}

static void burn(unsigned ms) {
    LARGE_INTEGER start, frequency, now;
    QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&start);
    volatile unsigned value = 1;
    do {
        for (int i = 0; i < 2048; ++i) value = value * 1664525u + 1013904223u;
        QueryPerformanceCounter(&now);
    } while ((now.QuadPart - start.QuadPart) * 1000 < frequency.QuadPart * ms);
}

static int connect_to(const std::string& address, int port) {
    WSADATA info;
    int error = WSAStartup(MAKEWORD(2, 2), &info);
    if (error) return error;
    SOCKET sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == INVALID_SOCKET) {
        error = WSAGetLastError();
    } else {
        sockaddr_in target{};
        target.sin_family = AF_INET;
        target.sin_port = htons(static_cast<u_short>(port));
        InetPtonA(AF_INET, address.c_str(), &target.sin_addr);
        u_long nonblocking = 1;
        ioctlsocket(sock, FIONBIO, &nonblocking);
        error = connect(sock, reinterpret_cast<sockaddr*>(&target), sizeof(target)) == 0 ? 0 : WSAGetLastError();
        if (error == WSAEWOULDBLOCK) {
            fd_set writable, errors;
            FD_ZERO(&writable);
            FD_ZERO(&errors);
            FD_SET(sock, &writable);
            FD_SET(sock, &errors);
            timeval deadline{0, 100000};
            int ready = select(0, nullptr, &writable, &errors, &deadline);
            if (ready > 0) {
                int size = sizeof(error);
                if (getsockopt(sock, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&error), &size) != 0)
                    error = WSAGetLastError();
            } else {
                error = ready == 0 ? WSAETIMEDOUT : WSAGetLastError();
            }
        }
        closesocket(sock);
    }
    WSACleanup();
    return error;
}

int main() {
    std::string line, mode, arg;
    if (!std::getline(std::cin, line)) return 1;
    if (line.rfind("INIT 1 0 probe:", 0) == 0) {
        mode = line.substr(15);
        auto separator = mode.find('|');
        if (separator != std::string::npos) {
            arg = mode.substr(separator + 1);
            mode.resize(separator);
        }
    }
    std::cout << "READY\n" << std::flush;
    if (mode == "background") burn(40);
    int tick = 0;
    bool remembered = false;
    while (std::getline(std::cin, line)) {
        if (mode == "wall") Sleep(1500);
        if (mode == "crash") RaiseException(0xE0000042, EXCEPTION_NONCONTINUABLE, 0, nullptr);
        if (mode == "flood") std::cout << std::string(70000, 'A') << std::flush;
        if (mode == "utf8") std::cout << "\xff\n" << std::flush;
        if (mode == "stderr") std::cerr << std::string(80000, 'x') << "TAIL" << std::flush;

        int result = 0;
        if (mode == "read") result = open_file(wide(arg));
        if (mode == "write") result = open_file(wide(arg), true);
        if (mode == "env") result = GetEnvironmentVariableW(L"BRAWL_PROBE_SECRET", nullptr, 0);
        if (mode == "network") {
            auto sep = arg.find(':');
            result = connect_to(arg.substr(0, sep), std::stoi(arg.substr(sep + 1)));
        }
        if (mode == "child") {
            wchar_t image[MAX_PATH];
            GetModuleFileNameW(nullptr, image, MAX_PATH);
            STARTUPINFOW startup{};
            startup.cb = sizeof(startup);
            PROCESS_INFORMATION process{};
            if (CreateProcessW(image, nullptr, nullptr, nullptr, FALSE, CREATE_SUSPENDED,
                               nullptr, nullptr, &startup, &process)) {
                TerminateProcess(process.hProcess, 1);
                CloseHandle(process.hThread);
                CloseHandle(process.hProcess);
            } else {
                result = GetLastError();
            }
        }
        if (mode == "memory") {
            auto alloc = [](int mib) { return VirtualAlloc(nullptr, size_t(mib) << 20,
                                                          MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE); };
            auto baseline = alloc(64);
            auto crossed = alloc(220);
            auto large = alloc(300);
            result = (baseline != nullptr) + 2 * (crossed != nullptr) + 4 * (large != nullptr);
        }
        if (mode == "threads") {
            std::vector<std::thread> workers;
            for (int i = 0; i < 4; ++i) workers.emplace_back([] { burn(40); });
            for (auto& worker : workers) worker.join();
        }
        if (mode == "affinity") {
            DWORD_PTR mask, system;
            if (GetProcessAffinityMask(GetCurrentProcess(), &mask, &system)) {
                result = (mask && (mask & (mask - 1)) == 0) +
                         2 * (SetThreadAffinityMask(GetCurrentThread(), system) != 0);
            }
        }
        if ((mode == "candidate" || mode == "severe") && tick == 20) {
            burn(mode == "severe" ? 35 : 15);
            remembered = true;
        }
        if (mode == "repeated") burn(30);
        std::cout << "ACTION " << tick << ' ';
        if (mode == "candidate" || mode == "severe") {
            if (tick == 19) std::cout << R"({"act":"attack","aim":[25,8]})";
            else if (tick == 20) std::cout << R"({"act":"super","move":[1,0]})";
            else if (remembered && tick == 21) std::cout << R"({"move":[0,1]})";
            else std::cout << "{}";
        } else if (mode == "own_marker") {
            int error = 0;
            const auto path = profile_marker(error);
            std::cout << "{\"path\":" << std::quoted(path) << ",\"error\":" << error << '}';
        } else if (mode.empty() || mode == "repeated") {
            std::cout << "{}";
        } else {
            std::cout << "{\"probe\":" << result << "}";
        }
        std::cout << '\n' << std::flush;
        ++tick;
    }
}

