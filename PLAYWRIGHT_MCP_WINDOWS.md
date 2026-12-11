# Playwright MCP для Claude Code на Windows: памятка

## 0. Если не открывается панель Claude Code (ошибка service worker)

Ошибка: `Could not register service worker: InvalidStateError`. Это баг кэша VS Code, к MCP не относится.

1. Полностью закрыть VS Code.
2. В PowerShell:
   ```powershell
   Get-Process Code -ErrorAction SilentlyContinue | Stop-Process -Force
   Remove-Item -Recurse -Force "$env:APPDATA\Code\Service Worker" -ErrorAction SilentlyContinue
   Remove-Item -Recurse -Force "$env:APPDATA\Code\Cache" -ErrorAction SilentlyContinue
   Remove-Item -Recurse -Force "$env:APPDATA\Code\CachedData" -ErrorAction SilentlyContinue
   Remove-Item -Recurse -Force "$env:APPDATA\Code\GPUCache" -ErrorAction SilentlyContinue
   Remove-Item -Recurse -Force "$env:APPDATA\Code\Code Cache" -ErrorAction SilentlyContinue
   ```
3. Запустить VS Code. Если не помогло: `code --disable-gpu`.

## 1. Установить Node.js (нужны права администратора)

Нужна версия 18 или новее (LTS).

- Через winget:
  ```powershell
  winget install OpenJS.NodeJS.LTS --source winget
  ```
  (`--source winget` нужен, потому что источник `msstore` даёт ошибку сертификата.)
- Если winget не работает: скачать `.msi` (LTS) с https://nodejs.org через браузер и установить, оставив галочку «Add to PATH».
- Без прав администратора: скачать Windows Binary (`.zip`), распаковать, например, в `C:\Users\<вы>\nodejs` и добавить папку в пользовательский PATH.

Затем **полностью перезапустить VS Code** и проверить:
```powershell
node --version
npx --version
```

## 2. Создать `.mcp.json` в корне проекта

Это файл, а не папка. Содержимое для Windows:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "cmd",
      "args": ["/c", "npx", "@playwright/mcp@latest"]
    }
  }
}
```

Обёртка `cmd /c` обязательна: без неё Claude Code не может запустить `npx` на Windows, и сервер падает с `Connection closed`.

То же самое одной командой:
```powershell
claude mcp add playwright --scope project -- cmd /c npx @playwright/mcp@latest
```

## 3. Подключить

1. Перезапустить сессию Claude Code (или в окне MCP нажать **Reconnect**).
2. Подтвердить использование MCP-сервера из `.mcp.json`, если спросит.
3. Проверить: `claude mcp list`. У playwright должен быть статус Connected.

Первый запуск может идти минуту: `npx` скачивает пакет.

## 4. Если не работает

| Симптом | Что делать |
|---|---|
| `Connection closed` | Проверить, что Node установлен, и что в `.mcp.json` есть `cmd /c` |
| Нет браузера | `npx playwright install chromium` |
| Ошибки `SELF_SIGNED_CERT_IN_CHAIN` / `UNABLE_TO_GET_ISSUER_CERT_LOCALLY` | Корпоративный прокси подменяет сертификат: нужен корневой сертификат компании (`NODE_EXTRA_CA_CERTS`) или помощь IT |
| Непонятно, что падает | Запустить вручную `npx @playwright/mcp@latest` и посмотреть ошибку |
| Сломан конфиг | Проверить JSON: `Get-Content "$env:USERPROFILE\.claude.json" \| ConvertFrom-Json \| Out-Null` |
