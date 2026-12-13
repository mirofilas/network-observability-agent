# Blind hold-out pack (`pack_blind`, seed 20261125)

Prepared by Boris Smolinský via `netobs/eval/generate_blind_holdout.py` in the exact format of `network_observability_test_pack_v2`.
Give the agent only `scenario_manifest.json`, `topology.json` and `metrics/`; `expected_results.json` is the oracle.

| ID | Problem type | Device | Link | Scenario |
|---|---|---|---|---|
| b01 | `normal` | – | – | Normální provoz s krátkou plánovanou zálohou |
| b02 | `normal` | – | – | Normální provoz s izolovanými minutovými výkyvy |
| b03 | `latency_degradation` | core-r1 | – | Zvýšená latence na páteřním routeru s propagací za router |
| b04 | `latency_degradation` | access-sw1 | – | Pozdní nárůst latence na přepínači po dřívějším výkyvu CPU serveru |
| b05 | `packet_loss_with_interface_errors` | access-sw1 | – | Ztrátovost paketů a chyby rozhraní na přístupovém přepínači |
| b06 | `packet_loss_with_interface_errors` | core-r1 | – | Dvě vlny chyb rozhraní a ztrátovosti na páteřním routeru |
| b07 | `link_congestion` | srv-app1 | link-access-server | Přetížení síťového rozhraní serveru (link-access-server) |
| b08 | `link_congestion` | access-sw1 | link-core-access | Přetížení uplinku po nesouvisejícím krátkém výkyvu CPU routeru |
| b09 | `server_overload_and_service_outage` | srv-app1 | – | Postupný nárůst CPU serveru a následný výpadek aplikační služby |
| b10 | `optical_signal_degradation` | access-sw1 | link-core-access | Pozvolná degradace optického příjmu na access-sw1 (včasné varování) |
| b11 | `optical_signal_degradation` | core-r1 | link-core-access | Pozvolná degradace optického příjmu na core-r1 s běžným provozním výkyvem na serveru |
| b12 | `intermittent_flapping` | core-r1 | – | Opakované krátké výpadky páteřního routeru (flapping) |
