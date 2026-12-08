# Run the remaining catalog installs as a batch.
#
# Why this exists: passing -Types through `powershell.exe -File ... -Types a b c`
# does not bind as an array. The binder swallows the following tokens, and
# `-MaxWaitSec` ends up receiving the string "aider" (ParameterArgumentTransformationError).
# Passing the array from inside a real PowerShell session is the reliable form.
# nanoclaw is included on purpose: its catalog spec needs Docker/WSL2 and will
# most likely fail, but leaving it out would hide the failure instead of reporting it.
$types = @(
  'pi', 'goose', 'aider', 'copilot', 'codebuddy',
  'hermes', 'kiro', 'mimo-code', 'openworker', 'mini-swe-agent',
  'cursor', 'amp', 'codearts', 'antigravity', 'qoder',
  'qoder-cn', 'openclaw', 'nanoclaw'
)

& (Join-Path $PSScriptRoot 'install_catalog_agents.ps1') -Types $types -PollSec 15 -MaxWaitSec 900 -CommitGuardGB 20
