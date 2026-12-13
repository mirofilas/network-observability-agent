# Evaluation 20261124-192329 (pack_h1)

- Pack: `pack_h1`, mode: **snapshot**
- Model: `claude-opus-5-5`, effort `high`, harness `claude -p` (Claude Code 2.1.331 (Claude Code))
- Action cap in the export step: none
- Early-warning input cutoffs: h04 <= 10:40, h05 <= 10:45
- Agent runs: -

## Summary

| System | Runs | Score (mean) | Min–max | Scenarios fully correct | Action precision | False alarms | Failed runs | Tool calls / scenario | Time / scenario | Cost-equiv. |
|---|---|---|---|---|---|---|---|---|---|---|
| Rule baseline | 1 | 38.00/42 | 38–38 | 10.0/12 | 100% | 1/2 | 0 | – | – | – |
| LLM agent | 4 | 42.00/42 | 42–42 | 12.0/12 | 71% | 0/8 | 0 | 9.2 | 25 s | 4.78 USD |

Action precision = share of recommended actions in the oracle's acceptable set (the official scorer ignores extra actions). False alarms = problems reported on scenarios whose oracle is `normal` (summed over runs).

## Pass rate per check

| Check | Rule baseline | LLM agent |
|---|---|---|
| h01:observed_device | 0% | 100% |
| h01:problem_type | 0% | 100% |
| h01:recommended_actions | 0% | 100% |
| h02:observed_device | 100% | 100% |
| h02:problem_type | 100% | 100% |
| h02:recommended_actions | 100% | 100% |
| h03:observed_device | 100% | 100% |
| h03:problem_type | 100% | 100% |
| h03:recommended_actions | 100% | 100% |
| h04:early_warning_on_time | 100% | 100% |
| h04:observed_device | 100% | 100% |
| h04:problem_type | 100% | 100% |
| h04:recommended_actions | 100% | 100% |
| h04:suspected_link_id | 100% | 100% |
| h05:early_warning_on_time | 100% | 100% |
| h05:observed_device | 100% | 100% |
| h05:problem_type | 100% | 100% |
| h05:recommended_actions | 100% | 100% |
| h05:suspected_link_id | 100% | 100% |
| h06:observed_device | 100% | 100% |
| h06:problem_type | 100% | 100% |
| h06:recommended_actions | 100% | 100% |
| h07:observed_device | 100% | 100% |
| h07:problem_type | 100% | 100% |
| h07:recommended_actions | 100% | 100% |
| h07:suspected_link_id | 100% | 100% |
| h08:observed_device | 100% | 100% |
| h08:problem_type | 100% | 100% |
| h08:recommended_actions | 100% | 100% |
| h09:observed_device | 100% | 100% |
| h09:problem_type | 100% | 100% |
| h09:recommended_actions | 100% | 100% |
| h10:observed_device | 100% | 100% |
| h10:problem_type | 100% | 100% |
| h10:recommended_actions | 100% | 100% |
| h10:suspected_link_id | 100% | 100% |
| h11:observed_device | 100% | 100% |
| h11:problem_type | 100% | 100% |
| h11:recommended_actions | 100% | 100% |
| h12:observed_device | 0% | 100% |
| h12:problem_type | 100% | 100% |
| h12:recommended_actions | 100% | 100% |

## Early warning

- h04, Rule baseline: decision at 10:40, 7 min before first interface errors, 12 min before significant packet loss (1/1 runs warned).
- h04, LLM agent: decision at 10:40, 7 min before first interface errors, 12 min before significant packet loss (4/4 runs warned).
- h05, Rule baseline: decision at 10:45, 7 min before first interface errors, 11 min before significant packet loss (1/1 runs warned).
- h05, LLM agent: decision at 10:45, 7 min before first interface errors, 11 min before significant packet loss (4/4 runs warned).

## Predictions per run

### Rule baseline

| Run | h01 | h02 | h03 | h04 | h05 | h06 | h07 | h08 | h09 | h10 | h11 | h12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | latency_degradation<br>srv-app1<br>inspect_latency_path, check_link_utilization | normal<br>None<br> | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | link_congestion<br>srv-app1<br>inspect_interface_utilization, inspect_traffic_sources | intermittent_flapping<br>core-r1<br>inspect_interface_stability, check_port_and_power | latency_degradation<br>access-sw1<br>inspect_latency_path, check_link_utilization | link_congestion<br>access-sw1<br>inspect_interface_utilization, inspect_traffic_sources | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link |

### LLM agent

| Run | h01 | h02 | h03 | h04 | h05 | h06 | h07 | h08 | h09 | h10 | h11 | h12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | normal<br>None<br> | normal<br>None<br> | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | link_congestion<br>srv-app1<br>inspect_traffic_sources, check_link_utilization, inspect_interface_utilization | intermittent_flapping<br>core-r1<br>inspect_interface_stability, inspect_interface_errors, check_physical_link | latency_degradation<br>access-sw1<br>inspect_latency_path | link_congestion<br>access-sw1<br>inspect_traffic_sources, check_link_utilization, inspect_interface_utilization | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability |
| 2 | normal<br>None<br> | normal<br>None<br> | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path, inspect_interface_errors | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | link_congestion<br>srv-app1<br>inspect_traffic_sources, inspect_interface_utilization, check_link_utilization | intermittent_flapping<br>core-r1<br>inspect_interface_stability, inspect_interface_errors, check_physical_link | latency_degradation<br>access-sw1<br>inspect_latency_path, inspect_interface_stability, inspect_interface_errors | link_congestion<br>access-sw1<br>check_link_utilization, inspect_traffic_sources, inspect_interface_utilization | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability |
| 3 | normal<br>None<br> | normal<br>None<br> | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | link_congestion<br>srv-app1<br>inspect_traffic_sources, inspect_interface_utilization, check_link_utilization | intermittent_flapping<br>core-r1<br>inspect_interface_stability, inspect_interface_errors, check_physical_link | latency_degradation<br>access-sw1<br>inspect_latency_path, inspect_interface_utilization, inspect_traffic_sources | link_congestion<br>access-sw1<br>inspect_traffic_sources, check_link_utilization, inspect_interface_utilization | latency_degradation<br>core-r1<br>inspect_latency_path | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability |
| 4 | normal<br>None<br> | normal<br>None<br> | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path, inspect_interface_errors | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | link_congestion<br>srv-app1<br>inspect_traffic_sources, inspect_interface_utilization, check_link_utilization | intermittent_flapping<br>core-r1<br>inspect_interface_stability, inspect_interface_errors, check_physical_link | latency_degradation<br>access-sw1<br>inspect_latency_path, check_link_utilization | link_congestion<br>access-sw1<br>inspect_traffic_sources, check_link_utilization, inspect_interface_utilization | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link |
