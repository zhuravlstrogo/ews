#Requires -Version 7.2
<#
Read-only Teams client using the official Microsoft Graph PowerShell SDK.
No custom Client ID is needed. Normal user/admin consent and tenant policies apply.

Install once: Install-Module Microsoft.Graph.Authentication -Scope CurrentUser
Run: pwsh -NoProfile -File ./teams_read.ps1 -LoginHint user@example.com
Only interactive sign-in; no passwords, browser cookies, or token exports.
#>
[CmdletBinding()]
param(
    [string]$Tenant = 'organizations',
    [string]$LoginHint,
    [string]$ChatId,
    [switch]$DeviceCode,
    [switch]$SignInOnly,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$Graph = 'https://graph.microsoft.com/v1.0'

function Get-GraphPage([string]$Path) {
    $url = if ($Path.StartsWith('/')) { $Graph + $Path } else { $Path }
    $uri = [uri]$url
    if ($uri.Scheme -ne 'https' -or $uri.Host -ne 'graph.microsoft.com' -or
        -not $uri.IsDefaultPort -or $uri.UserInfo -or
        -not $uri.AbsolutePath.StartsWith('/v1.0/')) {
        throw 'Unexpected Microsoft Graph pagination URL.'
    }
    Invoke-MgGraphRequest -Method GET -Uri $url -OutputType Hashtable
}

function Get-GraphCollection([string]$Path) {
    $next = $Path
    while ($next) {
        $page = Get-GraphPage $next
        foreach ($item in $page['value']) { $item }
        $next = $page['@odata.nextLink']
    }
}

function Get-LastChatMessage([string]$Id) {
    $idPart = [uri]::EscapeDataString($Id)
    $next = '/chats/' + $idPart + '/messages?$top=50&$orderby=createdDateTime%20desc'
    while ($next) {
        $page = Get-GraphPage $next
        foreach ($message in $page['value']) {
            if ($message['messageType'] -eq 'message' -and -not $message['deletedDateTime']) {
                return $message
            }
        }
        $next = $page['@odata.nextLink']
    }
    return $null
}

try {
    if (-not (Get-Module -ListAvailable -Name Microsoft.Graph.Authentication)) {
        throw 'Install the official SDK: Install-Module Microsoft.Graph.Authentication -Scope CurrentUser'
    }
    Import-Module Microsoft.Graph.Authentication
    $connect = @{
        Scopes = @('User.Read', 'Chat.Read')
        TenantId = $Tenant
        ContextScope = 'Process'
        NoWelcome = $true
    }
    if ($DeviceCode) {
        $connect['UseDeviceAuthentication'] = $true
    } elseif ($LoginHint) {
        $connect['LoginHint'] = $LoginHint
    }
    # SDK device-code instructions use the success stream. Do not discard them;
    # keep them visible on stderr without mixing them into the JSON result.
    Connect-MgGraph @connect | ForEach-Object { [Console]::Error.WriteLine([string]$_) }
    $me = Get-GraphPage '/me?$select=id,displayName,userPrincipalName'
    if ($SignInOnly) {
        $me | ConvertTo-Json -Depth 5
        exit 0
    }

    if ($ChatId) {
        $idPart = [uri]::EscapeDataString($ChatId)
        $chats = @(Get-GraphPage ('/chats/' + $idPart))
    } else {
        $chats = @(Get-GraphCollection '/me/chats?$top=50&$expand=lastMessagePreview&$orderby=lastMessagePreview/createdDateTime%20desc')
    }

    # Check every chat, including later pages. A recent system event or an edit of
    # an old message must not hide a newer real message in another chat.
    $best = $null
    $bestChat = $null
    foreach ($chat in $chats) {
        $message = Get-LastChatMessage $chat['id']
        if ($message -and ($null -eq $best -or
            [DateTimeOffset]::Parse($message['createdDateTime']) -gt
            [DateTimeOffset]::Parse($best['createdDateTime']))) {
            $best = $message
            $bestChat = $chat
        }
    }
    if ($null -eq $best) {
        Write-Output 'No non-deleted chat messages found. Channel posts were not searched.'
        exit 0
    }
    $title = $bestChat['topic']
    if (-not $title) { $title = $bestChat['id'] }
    $sender = 'system/application'
    $identity = $best['from']
    if ($identity -and $identity['user'] -and $identity['user']['displayName']) {
        $sender = $identity['user']['displayName']
    } elseif ($identity -and $identity['application'] -and $identity['application']['displayName']) {
        $sender = $identity['application']['displayName']
    }
    $text = $best['body']['content']
    if ($best['body']['contentType'] -eq 'html') {
        $text = $text -replace '(?i)<br\s*/?>|</p>|</div>', "`n"
        $text = [System.Net.WebUtility]::HtmlDecode(($text -replace '<[^>]+>', ''))
    }
    $result = [ordered]@{
        account = $me['userPrincipalName']
        chat = $title
        chat_id = $bestChat['id']
        from = $sender
        at = $best['createdDateTime']
        text = ([string]$text).Trim()
        scope = 'personal, group and meeting chats; not channel posts'
    }
    if ($Json) {
        $result | ConvertTo-Json -Depth 6
    } else {
        Write-Output ('Account: ' + $result.account)
        Write-Output ('Chat:    ' + $result.chat)
        Write-Output ('From:    ' + $result.from)
        Write-Output ('Time:    ' + $result.at)
        Write-Output ('Text:    ' + $result.text)
        Write-Output ('Scope:   ' + $result.scope)
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    # Process-only context: do not export access tokens or retain a login cache.
    if (Get-Module Microsoft.Graph.Authentication) {
        Disconnect-MgGraph -ErrorAction SilentlyContinue | Out-Null
    }
}
