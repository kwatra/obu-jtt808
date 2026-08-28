[CmdletBinding()]
param(
    [string]$AwsProfile = "obu-pilot",
    [string]$Region = "ap-south-1",
    [string]$InstanceName = "obu-jtt808-pilot",
    [string]$TerminalId = "000000000001",
    [string]$SourceCidr,
    [string]$BlueprintId,
    [string]$BundleId,
    [string]$SnapshotTimeUtc = "20:00",
    [string]$SshKeyPath,
    [bool]$AllowBrowserSsh = $true,
    [switch]$EnableTestTls,
    [switch]$EnableDashboard,
    [string]$DashboardDomain,
    [string]$DashboardUsername = "operator",
    [string]$DashboardPasswordHashPath,
    [switch]$SkipAutomaticSnapshots,
    [switch]$SkipSmokeTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($PSVersionTable.PSVersion.Major -lt 7) {
    throw "This provisioner requires PowerShell 7 or newer (pwsh)."
}

$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptRoot "..\..")).Path
$StateDir = Join-Path $ScriptRoot ".state"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Require-Command([string]$Name, [string]$InstallHint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found. $InstallHint"
    }
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string[]]$Arguments,
        [switch]$Capture,
        [switch]$AllowFailure
    )
    if ($Capture) {
        $output = & $Command @Arguments 2>&1
        $exitCode = $LASTEXITCODE
        $text = ($output | ForEach-Object { "$_" }) -join "`n"
        if ($exitCode -ne 0 -and -not $AllowFailure) {
            throw "Command failed ($exitCode): $Command $($Arguments -join ' ')`n$text"
        }
        return [pscustomobject]@{ ExitCode = $exitCode; Output = $text }
    }

    & $Command @Arguments
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "Command failed ($exitCode): $Command $($Arguments -join ' ')"
    }
    return $exitCode
}

function Invoke-AwsJson {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    $allArguments = @($Arguments) + @(
        "--profile", $AwsProfile,
        "--region", $Region,
        "--no-cli-pager",
        "--output", "json"
    )
    $result = Invoke-Native -Command "aws" -Arguments $allArguments -Capture
    if ([string]::IsNullOrWhiteSpace($result.Output)) {
        return $null
    }
    return $result.Output | ConvertFrom-Json
}

function Write-AwsInputFile([string]$Name, [object]$Value) {
    $path = Join-Path $StateDir $Name
    Write-Utf8NoBom -Path $path -Value ($Value | ConvertTo-Json -Depth 12)
    return "file://$($path.Replace('\', '/'))"
}

function Write-Utf8NoBom([string]$Path, [string]$Value) {
    $encoding = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($Path, $Value, $encoding)
}

function Test-TcpPort([string]$HostName, [int]$Port, [int]$TimeoutMilliseconds = 2000) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync($HostName, $Port)
        return $task.Wait($TimeoutMilliseconds) -and $client.Connected
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}

Require-Command "aws" "Install AWS CLI v2 and restart PowerShell."
Require-Command "ssh" "Install the Windows OpenSSH Client optional feature."
Require-Command "scp" "Install the Windows OpenSSH Client optional feature."
Require-Command "ssh-keygen" "Install the Windows OpenSSH Client optional feature."
Require-Command "git" "Install Git for Windows."
if (-not $SkipSmokeTest) {
    Require-Command "python" "Install Python 3.11 or newer to run the local simulator."
    $pythonVersionResult = Invoke-Native -Command "python" -Arguments @(
        "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    ) -Capture
    $pythonVersion = [version]$pythonVersionResult.Output.Trim()
    if ($pythonVersion -lt [version]"3.11") {
        throw "The simulator requires Python 3.11 or newer; found $pythonVersion."
    }
}

if ($TerminalId -notmatch '^\d{12}$') {
    throw "TerminalId must contain exactly 12 digits for the legacy simulator flow."
}
if ($SnapshotTimeUtc -notmatch '^(?:[01]\d|2[0-3]):00$') {
    throw "SnapshotTimeUtc must be an hourly UTC value such as 20:00."
}
if ($InstanceName -notmatch '^[A-Za-z0-9][A-Za-z0-9_.-]{0,252}[A-Za-z0-9]$') {
    throw "InstanceName must start and end with an alphanumeric character and contain only letters, digits, dots, underscores, or hyphens."
}

$resolvedDashboardPasswordHashPath = $null
if ($EnableDashboard) {
    if (-not [string]::IsNullOrWhiteSpace($DashboardDomain) -and
        $DashboardDomain -notmatch '^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$') {
        throw "DashboardDomain must be a fully qualified DNS name such as dashboard.example.com."
    }
    if (-not [string]::IsNullOrWhiteSpace($DashboardDomain)) {
        $DashboardDomain = $DashboardDomain.ToLowerInvariant()
    }
    if ($DashboardUsername -notmatch '^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$') {
        throw "DashboardUsername must be 1-64 safe characters and start with a letter or digit."
    }
    if ([string]::IsNullOrWhiteSpace($DashboardPasswordHashPath) -or
        -not (Test-Path -LiteralPath $DashboardPasswordHashPath -PathType Leaf)) {
        throw "DashboardPasswordHashPath must name an existing file containing one Caddy bcrypt hash."
    }
    $resolvedDashboardPasswordHashPath = (Resolve-Path -LiteralPath $DashboardPasswordHashPath).Path
    $repoPrefix = $RepoRoot.TrimEnd('\') + '\'
    if ($resolvedDashboardPasswordHashPath.StartsWith($repoPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Keep the dashboard password hash outside the repository."
    }
    $dashboardPasswordHash = (Get-Content -Raw -LiteralPath $resolvedDashboardPasswordHashPath).Trim()
    if ($dashboardPasswordHash -notmatch '^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$') {
        throw "DashboardPasswordHashPath must contain exactly one bcrypt hash generated by Caddy."
    }
}
elseif (-not [string]::IsNullOrWhiteSpace($DashboardDomain) -or
        -not [string]::IsNullOrWhiteSpace($DashboardPasswordHashPath)) {
    throw "Use -EnableDashboard when supplying dashboard settings."
}

if ([string]::IsNullOrWhiteSpace($SourceCidr)) {
    Write-Step "Detecting this machine's public IPv4 address"
    $detectedIp = (Invoke-RestMethod -Uri "https://checkip.amazonaws.com" -TimeoutSec 15).Trim()
    $SourceCidr = "$detectedIp/32"
}
$sourceAddress = $SourceCidr.Split('/')[0]
$parsedAddress = $null
if (-not [System.Net.IPAddress]::TryParse($sourceAddress, [ref]$parsedAddress) -or
    $parsedAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork -or
    $SourceCidr -notmatch '/(?:[0-9]|[12][0-9]|3[0-2])$') {
    throw "SourceCidr must be an IPv4 CIDR, normally your public address followed by /32."
}

if ([string]::IsNullOrWhiteSpace($SshKeyPath)) {
    $safeInstanceName = $InstanceName -replace '[^A-Za-z0-9_.-]', '_'
    $SshKeyPath = Join-Path $HOME ".ssh\${safeInstanceName}_lightsail_rsa"
}
$SshKeyPath = [System.IO.Path]::GetFullPath($SshKeyPath)
$SshPublicKeyPath = "$SshKeyPath.pub"
$KeyPairName = "${InstanceName}-deploy"
$StaticIpName = "${InstanceName}-ip"
$KnownHostsPath = Join-Path $StateDir "known_hosts"

Write-Step "Verifying AWS identity and region"
$identity = Invoke-AwsJson @("sts", "get-caller-identity")
Write-Host "AWS account: $($identity.Account); principal: $($identity.Arn)"

Write-Step "Selecting an active Ubuntu blueprint and 1 GB Lightsail bundle"
$blueprints = (Invoke-AwsJson @("lightsail", "get-blueprints")).blueprints
if ([string]::IsNullOrWhiteSpace($BlueprintId)) {
    $preferredBlueprint = $blueprints | Where-Object {
        $_.isActive -and $_.blueprintId -eq "ubuntu_24_04"
    } | Select-Object -First 1
    if (-not $preferredBlueprint) {
        $preferredBlueprint = $blueprints | Where-Object {
            $_.isActive -and $_.type -eq "os" -and $_.blueprintId -match '^ubuntu'
        } | Sort-Object blueprintId -Descending | Select-Object -First 1
    }
    if (-not $preferredBlueprint) {
        throw "No active Ubuntu Lightsail blueprint was found in $Region."
    }
    $BlueprintId = $preferredBlueprint.blueprintId
}
elseif (-not ($blueprints | Where-Object { $_.isActive -and $_.blueprintId -eq $BlueprintId })) {
    throw "Blueprint '$BlueprintId' is not active in $Region."
}

$bundles = (Invoke-AwsJson @("lightsail", "get-bundles")).bundles
if ([string]::IsNullOrWhiteSpace($BundleId)) {
    $preferredBundle = $bundles | Where-Object {
        $_.isActive -and $_.ramSizeInGb -eq 1 -and $_.bundleId -notmatch 'ipv6'
    } | Sort-Object price | Select-Object -First 1
    if (-not $preferredBundle) {
        throw "No active 1 GB public-IPv4 Lightsail bundle was found in $Region."
    }
    $BundleId = $preferredBundle.bundleId
}
elseif (-not ($bundles | Where-Object { $_.isActive -and $_.bundleId -eq $BundleId })) {
    throw "Bundle '$BundleId' is not active in $Region."
}
Write-Host "Blueprint: $BlueprintId; bundle: $BundleId; allowed source: $SourceCidr"

Write-Step "Preparing a local RSA SSH key and importing only its public half"
if (-not (Test-Path $SshKeyPath)) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $SshKeyPath) | Out-Null
    Invoke-Native -Command "ssh-keygen" -Arguments @(
        "-q", "-t", "rsa", "-b", "3072", "-f", $SshKeyPath,
        "-N", "", "-C", "${InstanceName}-lightsail"
    ) | Out-Null
}
if (-not (Test-Path $SshPublicKeyPath)) {
    throw "SSH public key is missing: $SshPublicKeyPath"
}
$keyPairs = (Invoke-AwsJson @("lightsail", "get-key-pairs")).keyPairs
if (-not ($keyPairs | Where-Object { $_.name -eq $KeyPairName })) {
    $publicKeyBase64 = (Get-Content -Raw $SshPublicKeyPath).Trim()
    Invoke-AwsJson @(
        "lightsail", "import-key-pair",
        "--key-pair-name", $KeyPairName,
        "--public-key-base64", $publicKeyBase64
    ) | Out-Null
}

$regions = (Invoke-AwsJson @("lightsail", "get-regions", "--include-availability-zones")).regions
$selectedRegion = $regions | Where-Object { $_.name -eq $Region } | Select-Object -First 1
if (-not $selectedRegion) {
    throw "Lightsail region '$Region' was not returned by AWS."
}
$availabilityZone = $selectedRegion.availabilityZones |
    Where-Object { $_.state -eq "available" } |
    Select-Object -ExpandProperty zoneName -First 1
if (-not $availabilityZone) {
    throw "No available Lightsail availability zone was found in $Region."
}

Write-Step "Creating or reusing Lightsail instance '$InstanceName'"
$instances = (Invoke-AwsJson @("lightsail", "get-instances")).instances
$instance = $instances | Where-Object { $_.name -eq $InstanceName } | Select-Object -First 1
if (-not $instance) {
    $userData = Get-Content -Raw (Join-Path $ScriptRoot "cloud-init.yaml")
    $createInput = @{
        instanceNames = @($InstanceName)
        availabilityZone = $availabilityZone
        blueprintId = $BlueprintId
        bundleId = $BundleId
        userData = $userData
        keyPairName = $KeyPairName
        ipAddressType = "ipv4"
        tags = @(
            @{ key = "Project"; value = "obu-jtt808" },
            @{ key = "Environment"; value = "pilot" }
        )
    }
    $inputFile = Write-AwsInputFile "create-instance.json" $createInput
    Invoke-AwsJson @("lightsail", "create-instances", "--cli-input-json", $inputFile) | Out-Null
    Start-Sleep -Seconds 3
}

$instanceRunning = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    try {
        $state = (Invoke-AwsJson @(
            "lightsail", "get-instance-state", "--instance-name", $InstanceName
        )).state.name
    }
    catch {
        if ($attempt -ge 12) {
            throw
        }
        Start-Sleep -Seconds 5
        continue
    }
    if ($state -eq "running") {
        $instanceRunning = $true
        break
    }
    if ($state -in @("stopped", "terminated")) {
        throw "Instance entered unexpected state '$state'."
    }
    Start-Sleep -Seconds 5
}
if (-not $instanceRunning) {
    throw "Timed out waiting for Lightsail instance '$InstanceName' to run."
}

Write-Step "Allocating and attaching static IPv4 '$StaticIpName'"
$staticIps = (Invoke-AwsJson @("lightsail", "get-static-ips")).staticIps
$staticIp = $staticIps | Where-Object { $_.name -eq $StaticIpName } | Select-Object -First 1
if (-not $staticIp) {
    Invoke-AwsJson @(
        "lightsail", "allocate-static-ip", "--static-ip-name", $StaticIpName
    ) | Out-Null
    for ($attempt = 1; $attempt -le 12 -and -not $staticIp; $attempt++) {
        Start-Sleep -Seconds 2
        $staticIps = (Invoke-AwsJson @("lightsail", "get-static-ips")).staticIps
        $staticIp = $staticIps | Where-Object { $_.name -eq $StaticIpName } | Select-Object -First 1
    }
    if (-not $staticIp) {
        throw "Static IP '$StaticIpName' was allocated but did not become visible."
    }
}
$attachedTo = if ($staticIp.PSObject.Properties.Name -contains "attachedTo") {
    $staticIp.attachedTo
} else {
    $null
}
if ($attachedTo -and $attachedTo -ne $InstanceName) {
    throw "Static IP '$StaticIpName' is attached to '$attachedTo', not '$InstanceName'."
}
if ($attachedTo -ne $InstanceName) {
    Invoke-AwsJson @(
        "lightsail", "attach-static-ip",
        "--static-ip-name", $StaticIpName,
        "--instance-name", $InstanceName
    ) | Out-Null
}
$StaticIpAddress = $staticIp.ipAddress
if ([string]::IsNullOrWhiteSpace($StaticIpAddress)) {
    $StaticIpAddress = ((Invoke-AwsJson @("lightsail", "get-static-ips")).staticIps |
        Where-Object { $_.name -eq $StaticIpName } |
        Select-Object -ExpandProperty ipAddress -First 1)
}

if ($EnableDashboard) {
    if ([string]::IsNullOrWhiteSpace($DashboardDomain)) {
        $DashboardDomain = $StaticIpAddress
        Write-Step "Using the static IPv4 address for dashboard HTTPS"
    }
    else {
        Write-Step "Verifying dashboard DNS before opening HTTPS"
        try {
            $dashboardAddresses = [System.Net.Dns]::GetHostAddresses($DashboardDomain) |
                ForEach-Object { $_.ToString() }
        }
        catch {
            throw "DashboardDomain '$DashboardDomain' did not resolve. Point its A record to $StaticIpAddress before deployment."
        }
        if ($StaticIpAddress -notin $dashboardAddresses) {
            throw "DashboardDomain '$DashboardDomain' does not resolve to the pilot static IP $StaticIpAddress."
        }
    }
}

Write-Step "Replacing public firewall rules with the pilot allow-list"
$sshPort = @{
    fromPort = 22
    toPort = 22
    protocol = "tcp"
    cidrs = @($SourceCidr)
}
if ($AllowBrowserSsh) {
    $sshPort.cidrListAliases = @("lightsail-connect")
}
$portInfos = @(
    $sshPort,
    @{
        fromPort = 6807
        toPort = 6807
        protocol = "tcp"
        cidrs = @($SourceCidr)
    }
)
if ($EnableTestTls) {
    $portInfos += @{
        fromPort = 6808
        toPort = 6808
        protocol = "tcp"
        cidrs = @($SourceCidr)
    }
}
if ($EnableDashboard) {
    $portInfos += @{
        fromPort = 443
        toPort = 443
        protocol = "tcp"
        cidrs = @("0.0.0.0/0")
    }
}
$firewallInput = Write-AwsInputFile "firewall.json" @{
    instanceName = $InstanceName
    portInfos = $portInfos
}
Invoke-AwsJson @(
    "lightsail", "put-instance-public-ports", "--cli-input-json", $firewallInput
) | Out-Null

if (-not $SkipAutomaticSnapshots) {
    Write-Step "Enabling seven-day rolling automatic snapshots at $SnapshotTimeUtc UTC"
    $instanceDetails = (Invoke-AwsJson @(
        "lightsail", "get-instance", "--instance-name", $InstanceName
    )).instance
    $snapshotAddOn = $instanceDetails.addOns |
        Where-Object { $_.name -eq "AutoSnapshot" } |
        Select-Object -First 1
    $snapshotMatches = $snapshotAddOn -and
        $snapshotAddOn.status -eq "Enabled" -and
        $snapshotAddOn.snapshotTimeOfDay -eq $SnapshotTimeUtc
    if (-not $snapshotMatches) {
        $snapshotInput = Write-AwsInputFile "snapshot.json" @{
            resourceName = $InstanceName
            addOnRequest = @{
                addOnType = "AutoSnapshot"
                autoSnapshotAddOnRequest = @{ snapshotTimeOfDay = $SnapshotTimeUtc }
            }
        }
        Invoke-AwsJson @(
            "lightsail", "enable-add-on", "--cli-input-json", $snapshotInput
        ) | Out-Null
    }
}

Write-Step "Waiting for SSH and cloud-init"
$sshBaseArguments = @(
    "-i", $SshKeyPath,
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=10",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "UserKnownHostsFile=$KnownHostsPath"
)
$sshReady = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    if (Test-TcpPort $StaticIpAddress 22) {
        $probe = Invoke-Native -Command "ssh" -Arguments (
            $sshBaseArguments + @("ubuntu@$StaticIpAddress", "echo ready")
        ) -Capture -AllowFailure
        if ($probe.ExitCode -eq 0) {
            $sshReady = $true
            break
        }
    }
    Start-Sleep -Seconds 5
}
if (-not $sshReady) {
    throw "Timed out waiting for SSH at $StaticIpAddress. Check port 22 and SourceCidr."
}
${cloudInitResult} = Invoke-Native -Command "ssh" -Arguments (
    $sshBaseArguments + @("ubuntu@$StaticIpAddress", "sudo cloud-init status --wait")
) -Capture -AllowFailure
if ($cloudInitResult.ExitCode -ne 0) {
    $prerequisiteProbe = Invoke-Native -Command "ssh" -Arguments (
        $sshBaseArguments + @(
            "ubuntu@$StaticIpAddress",
            "test -f /var/lib/cloud/instance/obu-jtt808-prerequisites-ready"
        )
    ) -Capture -AllowFailure
    if ($prerequisiteProbe.ExitCode -ne 0) {
        throw "cloud-init failed and the prerequisite marker is absent.`n$($cloudInitResult.Output)"
    }
    Write-Warning "cloud-init reports an earlier error, but the prerequisite marker is present; continuing."
}

Write-Step "Packaging committed source and installing it as a versioned release"
$commitResult = Invoke-Native -Command "git" -Arguments @(
    "-C", $RepoRoot, "rev-parse", "HEAD"
) -Capture
$Commit = $commitResult.Output.Trim()
$dirtyResult = Invoke-Native -Command "git" -Arguments @(
    "-C", $RepoRoot, "status", "--porcelain"
) -Capture
if (-not [string]::IsNullOrWhiteSpace($dirtyResult.Output)) {
    Write-Warning "The worktree has uncommitted changes. The deployment contains committed HEAD $Commit only."
}
$ArchivePath = Join-Path $StateDir "obu-jtt808-$Commit.tar.gz"
Invoke-Native -Command "git" -Arguments @(
    "-C", $RepoRoot, "archive", "--format=tar.gz", "-o", $ArchivePath, "HEAD"
) | Out-Null

$remoteInstaller = Join-Path $ScriptRoot "remote-install.sh"
$scpBaseArguments = @(
    "-i", $SshKeyPath,
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "UserKnownHostsFile=$KnownHostsPath"
)
Invoke-Native -Command "scp" -Arguments (
    $scpBaseArguments + @(
        $ArchivePath,
        $remoteInstaller,
        "ubuntu@${StaticIpAddress}:/tmp/"
    )
) | Out-Null

$remoteDashboardHash = "-"
if ($EnableDashboard) {
    $remoteDashboardHash = "/tmp/obu-jtt808-dashboard-password.hash"
    Invoke-Native -Command "scp" -Arguments (
        $scpBaseArguments + @(
            $resolvedDashboardPasswordHashPath,
            "ubuntu@${StaticIpAddress}:$remoteDashboardHash"
        )
    ) | Out-Null
}

$tlsFlag = if ($EnableTestTls) { "true" } else { "false" }
$dashboardFlag = if ($EnableDashboard) { "true" } else { "false" }
$dashboardDomainArgument = if ($EnableDashboard) { $DashboardDomain } else { "-" }
$dashboardUsernameArgument = if ($EnableDashboard) { $DashboardUsername } else { "-" }
$remoteArchive = "/tmp/$(Split-Path -Leaf $ArchivePath)"
$installCommand = "sudo /bin/bash /tmp/remote-install.sh $Commit $SourceCidr $TerminalId $remoteArchive $tlsFlag $StaticIpAddress $dashboardFlag $dashboardDomainArgument $dashboardUsernameArgument $remoteDashboardHash"
Invoke-Native -Command "ssh" -Arguments (
    $sshBaseArguments + @("ubuntu@$StaticIpAddress", $installCommand)
) | Out-Null

Write-Step "Writing local simulator configurations"
$plainConfig = Get-Content -Raw (Join-Path $RepoRoot "config\simulator.example.json") |
    ConvertFrom-Json
$plainConfig.server.host = $StaticIpAddress
$plainConfig.server.port = 6807
$plainConfig.server.transport = "plain"
$plainConfig.terminal.terminal_id = $TerminalId
$plainConfigPath = Join-Path $StateDir "simulator.aws-plain.json"
Write-Utf8NoBom -Path $plainConfigPath -Value ($plainConfig | ConvertTo-Json -Depth 12)

$tlsConfigPath = $null
if ($EnableTestTls) {
    $certificatePath = Join-Path $StateDir "aws-test-server.crt"
    Invoke-Native -Command "scp" -Arguments (
        $scpBaseArguments + @(
            "ubuntu@${StaticIpAddress}:/home/ubuntu/aws-test-server.crt",
            $certificatePath
        )
    ) | Out-Null
    $tlsConfig = Get-Content -Raw (Join-Path $RepoRoot "config\simulator.example.json") |
        ConvertFrom-Json
    $tlsConfig.server.host = $StaticIpAddress
    $tlsConfig.server.port = 6808
    $tlsConfig.server.transport = "tls"
    $tlsConfig.tls.ca_file = $certificatePath.Replace('\', '/')
    $tlsConfig.tls.server_hostname = $StaticIpAddress
    $tlsConfig.terminal.terminal_id = $TerminalId
    $tlsConfigPath = Join-Path $StateDir "simulator.aws-tls.json"
    Write-Utf8NoBom -Path $tlsConfigPath -Value ($tlsConfig | ConvertTo-Json -Depth 12)
}

$deploymentState = [ordered]@{
    awsAccount = $identity.Account
    awsProfile = $AwsProfile
    region = $Region
    availabilityZone = $availabilityZone
    instanceName = $InstanceName
    staticIpName = $StaticIpName
    staticIp = $StaticIpAddress
    sourceCidr = $SourceCidr
    blueprintId = $BlueprintId
    bundleId = $BundleId
    commit = $Commit
    terminalId = $TerminalId
    plainPort = 6807
    testTlsEnabled = [bool]$EnableTestTls
    tlsPort = if ($EnableTestTls) { 6808 } else { $null }
    dashboardEnabled = [bool]$EnableDashboard
    dashboardDomain = if ($EnableDashboard) { $DashboardDomain } else { $null }
    dashboardHttpsPort = if ($EnableDashboard) { 443 } else { $null }
    sshKeyPath = $SshKeyPath
    createdAtUtc = [DateTime]::UtcNow.ToString("o")
}
$deploymentStatePath = Join-Path $StateDir "deployment.json"
Write-Utf8NoBom -Path $deploymentStatePath -Value (
    $deploymentState | ConvertTo-Json -Depth 6
)

if (-not $SkipSmokeTest) {
    Write-Step "Running the complete plain TCP simulator flow"
    Push-Location $RepoRoot
    try {
        Invoke-Native -Command "python" -Arguments @(
            "-m", "jtt808_simulator", "--config", $plainConfigPath
        ) | Out-Null
        if ($EnableTestTls) {
            Write-Step "Running the complete verified TLS simulator flow"
            Invoke-Native -Command "python" -Arguments @(
                "-m", "jtt808_simulator", "--config", $tlsConfigPath
            ) | Out-Null
        }
    }
    finally {
        Pop-Location
    }
}

Write-Step "Deployment complete"
Write-Host "Static IP:       $StaticIpAddress"
Write-Host "Plain endpoint:  ${StaticIpAddress}:6807"
if ($EnableTestTls) {
    Write-Host "Test TLS:        ${StaticIpAddress}:6808"
}
if ($EnableDashboard) {
    Write-Host "Dashboard:       https://$DashboardDomain/"
}
Write-Host "Deployment state: $(Join-Path $StateDir 'deployment.json')"
Write-Host "Server logs: ssh -i `"$SshKeyPath`" ubuntu@$StaticIpAddress sudo journalctl -u obu-jtt808 -f"
