# Evaluation 20261125-185400 (pack_blind)

- Pack: `pack_blind`, mode: **replay**
- Model: `claude-opus-5-5`, effort `high`, harness `claude -p` (Claude Code 2.1.331 (Claude Code))
- Action cap in the export step: none
- Early-warning input cutoffs: b10 <= 10:38, b11 <= 10:40
- Agent runs: runs\eval_replay_pack_blind_20261125-185400

## Summary

| System | Runs | Score (mean) | Min–max | Scenarios fully correct | Action precision | False alarms | Failed runs | Tool calls / scenario | Time / scenario | Cost-equiv. |
|---|---|---|---|---|---|---|---|---|---|---|
| Rule baseline | 1 | 25.00/42 | 25–25 | 7.0/12 | 70% | 2/2 | 0 | – | – | – |
| LLM agent | 1 | 42.00/42 | 42–42 | 12.0/12 | 70% | 0/2 | 0 | 29.6 | 161 s | 5.65 USD |

Action precision = share of recommended actions in the oracle's acceptable set (the official scorer ignores extra actions). False alarms = problems reported on scenarios whose oracle is `normal` (summed over runs).

## Pass rate per check

| Check | Rule baseline | LLM agent |
|---|---|---|
| b01:observed_device | 0% | 100% |
| b01:problem_type | 0% | 100% |
| b01:recommended_actions | 0% | 100% |
| b02:observed_device | 0% | 100% |
| b02:problem_type | 0% | 100% |
| b02:recommended_actions | 0% | 100% |
| b03:observed_device | 100% | 100% |
| b03:problem_type | 100% | 100% |
| b03:recommended_actions | 100% | 100% |
| b04:observed_device | 0% | 100% |
| b04:problem_type | 0% | 100% |
| b04:recommended_actions | 0% | 100% |
| b05:observed_device | 100% | 100% |
| b05:problem_type | 100% | 100% |
| b05:recommended_actions | 100% | 100% |
| b06:observed_device | 100% | 100% |
| b06:problem_type | 100% | 100% |
| b06:recommended_actions | 100% | 100% |
| b07:observed_device | 100% | 100% |
| b07:problem_type | 100% | 100% |
| b07:recommended_actions | 100% | 100% |
| b07:suspected_link_id | 100% | 100% |
| b08:observed_device | 0% | 100% |
| b08:problem_type | 0% | 100% |
| b08:recommended_actions | 0% | 100% |
| b08:suspected_link_id | 0% | 100% |
| b09:observed_device | 100% | 100% |
| b09:problem_type | 100% | 100% |
| b09:recommended_actions | 100% | 100% |
| b10:early_warning_on_time | 100% | 100% |
| b10:observed_device | 100% | 100% |
| b10:problem_type | 100% | 100% |
| b10:recommended_actions | 100% | 100% |
| b10:suspected_link_id | 100% | 100% |
| b11:early_warning_on_time | 100% | 100% |
| b11:observed_device | 0% | 100% |
| b11:problem_type | 0% | 100% |
| b11:recommended_actions | 0% | 100% |
| b11:suspected_link_id | 0% | 100% |
| b12:observed_device | 100% | 100% |
| b12:problem_type | 100% | 100% |
| b12:recommended_actions | 100% | 100% |

## Early warning

- b10, Rule baseline: decision at 10:14, 32 min before first interface errors, 37 min before significant packet loss (1/1 runs warned).
- b10, LLM agent: decision at 10:14, 32 min before first interface errors, 37 min before significant packet loss (1/1 runs warned).
- b11, Rule baseline: decision at 10:16, 33 min before first interface errors, 38 min before significant packet loss (1/1 runs warned).
- b11, LLM agent: decision at 10:16, 33 min before first interface errors, 38 min before significant packet loss (1/1 runs warned).

## Detection time (replay)

First minute each system flagged a problem (decision_timestamp), against the start of the oracle event window.

| Scenario | Event starts | Rule baseline | LLM agent |
|---|---|---|---|
| b01 | 10:00 | 10:18 | – |
| b02 | 10:00 | 10:14 | – |
| b03 | 10:16 | 10:16 | 10:16 |
| b04 | 10:34 | 10:06 | 10:34 |
| b05 | 10:26 | 10:26 | 10:26 |
| b06 | 10:12 | 10:12 | 10:12 |
| b07 | 10:15 | 10:15 | 10:15 |
| b08 | 10:22 | 10:11 | 10:23 |
| b09 | 10:14 | 10:19 | 10:19 |
| b10 | 10:00 | 10:14 | 10:14 |
| b11 | 10:00 | 10:16 | 10:16 |
| b12 | 10:11 | 10:11 | 10:11 |

LLM agent: 4.8 watchdog wakes (agent calls) per scenario on average.

## Predictions per run

### Rule baseline

| Run | b01 | b02 | b03 | b04 | b05 | b06 | b07 | b08 | b09 | b10 | b11 | b12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | link_congestion<br>srv-app1<br>inspect_interface_utilization, inspect_traffic_sources | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | latency_degradation<br>core-r1<br>inspect_latency_path, check_link_utilization | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link | link_congestion<br>srv-app1<br>inspect_interface_utilization, inspect_traffic_sources | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | link_congestion<br>srv-app1<br>inspect_interface_utilization, inspect_traffic_sources | intermittent_flapping<br>core-r1<br>inspect_interface_stability, check_port_and_power |

### LLM agent

| Run | b01 | b02 | b03 | b04 | b05 | b06 | b07 | b08 | b09 | b10 | b11 | b12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | normal<br>None<br> | normal<br>None<br> | latency_degradation<br>core-r1<br>inspect_latency_path | latency_degradation<br>access-sw1<br>inspect_latency_path, inspect_interface_stability | packet_loss_with_interface_errors<br>access-sw1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | packet_loss_with_interface_errors<br>core-r1<br>inspect_interface_errors, check_physical_link, inspect_interface_stability | link_congestion<br>srv-app1<br>inspect_traffic_sources, inspect_interface_utilization, check_link_utilization | link_congestion<br>access-sw1<br>inspect_traffic_sources, check_link_utilization | server_overload_and_service_outage<br>srv-app1<br>inspect_server_cpu, check_application_service | optical_signal_degradation<br>access-sw1<br>inspect_optical_module, inspect_fiber_path | optical_signal_degradation<br>core-r1<br>inspect_optical_module, inspect_fiber_path | intermittent_flapping<br>core-r1<br>inspect_interface_stability, inspect_interface_errors, check_physical_link |
