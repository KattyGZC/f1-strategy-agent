# Reads infra/grafana/alerting/rules.json and names every rule Grafana would store but could never
# evaluate: its condition names no query of its own, or a query reads a data source the stack does
# not have. Grafana's provisioning API accepts both with a 200. With `--arg out promql` it prints
# instead every rule's PromQL as a Prometheus rule file, for promtool to parse.
def sources: ["grafanacloud-prom", "__expr__"];
if $out == "promql" then
  {groups: [{name: "check", rules: [
    .rules[] as $rule | $rule.data[] | select(.model.expr)
    | {record: "\($rule.uid | gsub("-"; "_"))_\(.refId)", expr: .model.expr}
  ]}]}
else
  [
    (.rules[] | select(.condition as $c | [.data[].refId] | index($c) | not)
      | "\(.uid): the condition \(.condition) names no query of the rule"),
    (.rules[] | .uid as $uid | .data[] | select(.datasourceUid as $d | sources | index($d) | not)
      | "\($uid): the query \(.refId) reads the data source \(.datasourceUid), which the stack does not have")
  ]
  | if length == 0 then "every rule's condition and data sources resolve" else error(join("; ")) end
end
