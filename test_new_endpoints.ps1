$sim = Invoke-RestMethod "http://localhost:8000/simulate/Manufacturing?cost_change_pct=5&revenue_change_pct=-2"
Write-Host "=== SCENARIO SIMULATOR ==="
Write-Host "Profit Impact: $($sim.impact.profit_impact_label)"
Write-Host "Cash Impact:   $($sim.impact.cash_impact_label)"
Write-Host "Baseline Profit: $($sim.baseline.profit)"
Write-Host "New Profit:      $($sim.scenario.new_profit)"

$ano = Invoke-RestMethod "http://localhost:8000/anomalies/Manufacturing"
Write-Host ""
Write-Host "=== ANOMALY DETECTION ==="
Write-Host "Total Anomalies: $($ano.total_anomalies)"
foreach ($a in $ano.anomalies) {
    Write-Host "[$($a.severity)] $($a.type) — $($a.date)"
}
