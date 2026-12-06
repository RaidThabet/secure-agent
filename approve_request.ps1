param(
    [Parameter(Mandatory = $true)]
    [Guid]$ApprovalId,

    [Parameter(Mandatory = $true)]
    [ValidateSet("APPROVED", "REJECTED")]
    [string]$Decision,

    [string]$BaseUrl = "http://localhost:9000"
)

$ErrorActionPreference = "Stop"
$username = Read-Host "Approver or admin username"
$securePassword = Read-Host "Password" -AsSecureString
$passwordPointer = [IntPtr]::Zero

try {
    $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
    $session = New-Object Microsoft.PowerShell.Commands.WebRequestSession

    $loginPage = Invoke-WebRequest `
        -Uri "$BaseUrl/login" `
        -WebSession $session `
        -UseBasicParsing `
        -TimeoutSec 10
    $loginCsrf = [regex]::Match(
        $loginPage.Content,
        'name="_csrf"[^>]*value="([^"]+)"'
    )
    if (-not $loginCsrf.Success) {
        throw "Could not find the login CSRF token."
    }

    $authenticated = $false
    try {
        $loginResponse = Invoke-WebRequest `
            -Uri "$BaseUrl/login" `
            -Method Post `
            -WebSession $session `
            -Body @{
                username = $username
                password = $password
                _csrf = $loginCsrf.Groups[1].Value
            } `
            -UseBasicParsing `
            -TimeoutSec 10
        $loginPath = ""
        if ($loginResponse.BaseResponse.ResponseUri) {
            $loginPath = $loginResponse.BaseResponse.ResponseUri.AbsolutePath
        } elseif ($loginResponse.BaseResponse.RequestMessage.RequestUri) {
            $loginPath = $loginResponse.BaseResponse.RequestMessage.RequestUri.AbsolutePath
        }
        $authenticated = $loginPath -ne "/login"
    } catch {
        $statusCode = 0
        $responsePath = ""
        if ($_.Exception.Response) {
            $response = $_.Exception.Response
            $statusCode = [int]$response.StatusCode
            if ($response.ResponseUri) {
                $responsePath = $response.ResponseUri.AbsolutePath
            } elseif ($response.RequestMessage.RequestUri) {
                $responsePath = $response.RequestMessage.RequestUri.AbsolutePath
            }
        }
        $authenticated = $statusCode -eq 404 -and $responsePath -eq "/"
        if (-not $authenticated) {
            throw "Admin/approver login failed."
        }
    }
    if (-not $authenticated) {
        throw "Admin/approver login failed."
    }

    $csrfPage = Invoke-WebRequest `
        -Uri "$BaseUrl/logout" `
        -WebSession $session `
        -UseBasicParsing `
        -TimeoutSec 10
    $csrf = [regex]::Match($csrfPage.Content, 'name="_csrf"[^>]*value="([^"]+)"')
    if (-not $csrf.Success) {
        throw "Could not obtain a CSRF token for the decision."
    }

    $body = @{ decision = $Decision } | ConvertTo-Json -Compress
    $result = Invoke-RestMethod `
        -Uri "$BaseUrl/api/approvals/$ApprovalId/decision" `
        -Method Post `
        -WebSession $session `
        -Headers @{ "X-CSRF-TOKEN" = $csrf.Groups[1].Value } `
        -ContentType "application/json" `
        -Body $body `
        -TimeoutSec 10

    if ($result.status -ne $Decision) {
        throw "The server returned an unexpected approval status."
    }
    Write-Output "Approval $ApprovalId is $($result.status), decided by $($result.decidedBy)."
} finally {
    if ($passwordPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    }
    $password = $null
}
