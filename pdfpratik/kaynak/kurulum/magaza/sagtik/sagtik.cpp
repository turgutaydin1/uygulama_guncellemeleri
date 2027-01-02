// PDFPratik'in Microsoft Store sürümündeki sağ tık menüsü.
//
// Store programları kayıt defterine menü yazamaz; menüyü Windows'a bu küçük kitaplık verir
// (IExplorerCommand). Hangi dosyada hangi işin çıkacağı core/shell.py'deki MENUS ile aynıdır.
// Yazılar paketteki sagtik.txt dosyasından okunur: dil <sekme> işlem <sekme> yazı.
// Seçilen iş, programı kurulu sürümle aynı biçimde başlatır: PDFPratik.exe --sag <işlem> "dosya" ...
//
// Derleme (Windows gerekmez):  python tools/sagtik_derle.py
#include <windows.h>
#include <shobjidl.h>
#include <shlwapi.h>
#include <shellapi.h>
#include <new>
#include <string>
#include <vector>

// {7C0B6B52-3C1E-4B57-9A0E-5D1F0C7A4E21}
static const CLSID CLSID_Menu = {0x7c0b6b52, 0x3c1e, 0x4b57, {0x9a, 0x0e, 0x5d, 0x1f, 0x0c, 0x7a, 0x4e, 0x21}};
static HINSTANCE g_module;
static LONG g_alive;

enum Kind { NONE = 0, PDF = 1, OFFICE = 2, IMAGE = 4 };
struct Action { const wchar_t *key; int kinds; bool mixed; };  // mixed: farklı türler bir arada seçilince de çıkar
static const Action ACTIONS[] = {
    {L"ac", PDF, false},      {L"pdf", OFFICE | IMAGE, false}, {L"birlestir", PDF | OFFICE | IMAGE, true},
    {L"sikistir", PDF, false}, {L"sifrele", PDF, false},        {L"word", PDF, false},
    {L"excel", PDF, false},    {L"resim", PDF, false},          {L"yazdir", PDF, false},
    {L"paylas", PDF | OFFICE | IMAGE, true}};
static const int COUNT = sizeof(ACTIONS) / sizeof(ACTIONS[0]);

static int kind_of(const wchar_t *path) {
    static const wchar_t *office[] = {L".doc", L".docx", L".xls", L".xlsx", L".ppt", L".pptx", L".txt"};
    static const wchar_t *image[] = {L".jpg", L".jpeg", L".png", L".bmp", L".gif", L".tif", L".tiff", L".webp"};
    const wchar_t *ext = PathFindExtensionW(path);
    if (!lstrcmpiW(ext, L".pdf")) return PDF;
    for (auto e : office) if (!lstrcmpiW(ext, e)) return OFFICE;
    for (auto e : image) if (!lstrcmpiW(ext, e)) return IMAGE;
    return NONE;
}

static std::wstring folder() {
    wchar_t path[MAX_PATH * 4];
    DWORD n = GetModuleFileNameW(g_module, path, ARRAYSIZE(path));
    std::wstring s(path, n);
    size_t cut = s.find_last_of(L'\\');
    return cut == std::wstring::npos ? s : s.substr(0, cut + 1);
}

static std::wstring setting(const wchar_t *name) {
    wchar_t value[64] = L"";
    DWORD size = sizeof(value);
    if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\PDFPratik\\PDFPratik", name, RRF_RT_REG_SZ, nullptr, value, &size)) return L"";
    return value;
}

// Programda seçili dil; seçilmemişse Windows'un dili
static std::wstring language() {
    std::wstring code = setting(L"language");
    if (code.empty()) {
        wchar_t name[LOCALE_NAME_MAX_LENGTH] = L"";
        LCIDToLocaleName(MAKELCID(GetUserDefaultUILanguage(), SORT_DEFAULT), name, ARRAYSIZE(name), 0);
        code = name;
        code = code.substr(0, code.find(L'-'));
    }
    return code;
}

static std::wstring texts() {
    HANDLE f = CreateFileW((folder() + L"sagtik.txt").c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE) return L"";
    std::string raw(65536, '\0');
    DWORD got = 0;
    ReadFile(f, &raw[0], (DWORD)raw.size(), &got, nullptr);
    CloseHandle(f);
    int n = MultiByteToWideChar(CP_UTF8, 0, raw.data(), (int)got, nullptr, 0);
    std::wstring out(n, L'\0');
    if (n) MultiByteToWideChar(CP_UTF8, 0, raw.data(), (int)got, &out[0], n);
    return out;
}

static std::wstring title_of(const wchar_t *action) {
    static const std::wstring all = L"\n" + texts();
    for (const std::wstring &code : {language(), std::wstring(L"en"), std::wstring(L"tr")}) {
        std::wstring head = L"\n" + code + L"\t" + action + L"\t";
        size_t at = all.find(head);
        if (at == std::wstring::npos) continue;
        at += head.size();
        return all.substr(at, all.find(L'\n', at) - at);
    }
    return action;
}

static std::wstring path_at(IShellItemArray *items, DWORD i) {
    IShellItem *item = nullptr;
    std::wstring path;
    if (SUCCEEDED(items->GetItemAt(i, &item))) {
        LPWSTR text = nullptr;
        if (SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &text))) {
            path = text;
            CoTaskMemFree(text);
        }
        item->Release();
    }
    return path;
}

// Seçimde hangi türler var? Menü hızlı açılsın diye ilk 100 dosyaya bakılır.
static int kinds_in(IShellItemArray *items) {
    DWORD n = 0;
    int found = NONE;
    if (!items || FAILED(items->GetCount(&n))) return NONE;
    for (DWORD i = 0; i < n && i < 100; i++) found |= kind_of(path_at(items, i).c_str());
    return found;
}

static bool fits(const Action &a, int kinds) {
    if (!kinds) return false;
    return a.mixed ? (a.kinds & kinds) != 0 : (kinds & ~a.kinds) == 0;
}

static void start(const Action &a, IShellItemArray *items) {
    DWORD n = 0;
    items->GetCount(&n);
    const std::wstring exe = folder() + L"PDFPratik.exe", head = L"\"" + exe + L"\" --sag " + a.key;
    std::vector<std::wstring> lines;  // komut satırı en çok 32767 harf: sığmayan dosyalar ikinci kopyayla gider, program birleştirir
    std::wstring line = head;
    for (DWORD i = 0; i < n; i++) {
        std::wstring path = path_at(items, i);
        if (!(kind_of(path.c_str()) & a.kinds)) continue;
        if (line.size() + path.size() + 4 > 30000) {
            lines.push_back(line);
            line = head;
        }
        line += L" \"" + path + L"\"";
    }
    if (line.size() > head.size()) lines.push_back(line);
    AllowSetForegroundWindow(ASFW_ANY);
    for (std::wstring &command : lines) {
        STARTUPINFOW si = {sizeof(si)};
        PROCESS_INFORMATION pi = {};
        if (CreateProcessW(exe.c_str(), &command[0], nullptr, nullptr, FALSE, 0, nullptr, nullptr, &si, &pi)) {
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
        }
    }
}

class SubCommands;

// action < 0: "PDFPratik" başlığı; ötekiler alt menüdeki işler
class Command : public IExplorerCommand {
    LONG refs = 1;
    int action;
public:
    explicit Command(int n) : action(n) { InterlockedIncrement(&g_alive); }
    virtual ~Command() { InterlockedDecrement(&g_alive); }
    IFACEMETHODIMP QueryInterface(REFIID id, void **out) override {
        if (!out) return E_POINTER;
        if (id == IID_IUnknown || id == IID_IExplorerCommand) {
            *out = static_cast<IExplorerCommand *>(this);
            AddRef();
            return S_OK;
        }
        *out = nullptr;
        return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs); }
    IFACEMETHODIMP_(ULONG) Release() override {
        LONG n = InterlockedDecrement(&refs);
        if (!n) delete this;
        return n;
    }
    IFACEMETHODIMP GetTitle(IShellItemArray *, LPWSTR *out) override {
        return SHStrDupW(action < 0 ? L"PDFPratik" : title_of(ACTIONS[action].key).c_str(), out);
    }
    IFACEMETHODIMP GetIcon(IShellItemArray *, LPWSTR *out) override {
        *out = nullptr;
        return action < 0 ? SHStrDupW((folder() + L"PDFPratik.exe,0").c_str(), out) : E_NOTIMPL;
    }
    IFACEMETHODIMP GetToolTip(IShellItemArray *, LPWSTR *out) override { *out = nullptr; return E_NOTIMPL; }
    IFACEMETHODIMP GetCanonicalName(GUID *out) override { *out = GUID_NULL; return S_OK; }
    IFACEMETHODIMP GetState(IShellItemArray *items, BOOL, EXPCMDSTATE *out) override {
        int kinds = kinds_in(items);
        bool on = action < 0 ? kinds && setting(L"shell_menu") != L"false" : fits(ACTIONS[action], kinds);
        *out = on ? ECS_ENABLED : ECS_HIDDEN;
        return S_OK;
    }
    IFACEMETHODIMP Invoke(IShellItemArray *items, IBindCtx *) override {
        if (action >= 0 && items) start(ACTIONS[action], items);
        return S_OK;
    }
    IFACEMETHODIMP GetFlags(EXPCMDFLAGS *out) override {
        *out = action < 0 ? ECF_HASSUBCOMMANDS : ECF_DEFAULT;
        return S_OK;
    }
    IFACEMETHODIMP EnumSubCommands(IEnumExplorerCommand **out) override;
};

class SubCommands : public IEnumExplorerCommand {
    LONG refs = 1;
    int at;
public:
    explicit SubCommands(int n) : at(n) { InterlockedIncrement(&g_alive); }
    virtual ~SubCommands() { InterlockedDecrement(&g_alive); }
    IFACEMETHODIMP QueryInterface(REFIID id, void **out) override {
        if (!out) return E_POINTER;
        if (id == IID_IUnknown || id == IID_IEnumExplorerCommand) {
            *out = static_cast<IEnumExplorerCommand *>(this);
            AddRef();
            return S_OK;
        }
        *out = nullptr;
        return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs); }
    IFACEMETHODIMP_(ULONG) Release() override {
        LONG n = InterlockedDecrement(&refs);
        if (!n) delete this;
        return n;
    }
    IFACEMETHODIMP Next(ULONG want, IExplorerCommand **out, ULONG *got) override {
        ULONG n = 0;
        for (; n < want && at < COUNT; n++, at++) out[n] = new (std::nothrow) Command(at);
        for (ULONG k = n; k < want; k++) out[k] = nullptr;
        if (got) *got = n;
        return n == want ? S_OK : S_FALSE;
    }
    IFACEMETHODIMP Skip(ULONG n) override { at = (int)(at + n < (ULONG)COUNT ? at + n : COUNT); return S_OK; }
    IFACEMETHODIMP Reset() override { at = 0; return S_OK; }
    IFACEMETHODIMP Clone(IEnumExplorerCommand **out) override {
        *out = new (std::nothrow) SubCommands(at);
        return *out ? S_OK : E_OUTOFMEMORY;
    }
};

IFACEMETHODIMP Command::EnumSubCommands(IEnumExplorerCommand **out) {
    *out = nullptr;
    if (action >= 0) return E_NOTIMPL;
    *out = new (std::nothrow) SubCommands(0);
    return *out ? S_OK : E_OUTOFMEMORY;
}

class Factory : public IClassFactory {
public:
    IFACEMETHODIMP QueryInterface(REFIID id, void **out) override {
        if (!out) return E_POINTER;
        if (id == IID_IUnknown || id == IID_IClassFactory) {
            *out = static_cast<IClassFactory *>(this);
            return S_OK;
        }
        *out = nullptr;
        return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return 2; }   // kitaplıkla birlikte yaşar
    IFACEMETHODIMP_(ULONG) Release() override { return 1; }
    IFACEMETHODIMP CreateInstance(IUnknown *outer, REFIID id, void **out) override {
        *out = nullptr;
        if (outer) return CLASS_E_NOAGGREGATION;
        Command *c = new (std::nothrow) Command(-1);
        if (!c) return E_OUTOFMEMORY;
        HRESULT hr = c->QueryInterface(id, out);
        c->Release();
        return hr;
    }
    IFACEMETHODIMP LockServer(BOOL on) override {
        on ? InterlockedIncrement(&g_alive) : InterlockedDecrement(&g_alive);
        return S_OK;
    }
};

extern "C" __declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID cls, REFIID id, void **out) {
    static Factory factory;
    *out = nullptr;
    return cls == CLSID_Menu ? factory.QueryInterface(id, out) : CLASS_E_CLASSNOTAVAILABLE;
}

extern "C" __declspec(dllexport) HRESULT WINAPI DllCanUnloadNow() { return g_alive ? S_FALSE : S_OK; }

extern "C" BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, void *) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = module;
        DisableThreadLibraryCalls(module);
    }
    return TRUE;
}
