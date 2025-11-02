#Slack Configuration
SLACK_USER_TOKEN=
SLACK_APP_ID=
INTERACTIVITY_URL="https://remediate-agent-remediate-agent.apps.cluster-df2jq.df2jq.sandbox2830.opentlc.com/slack/interactions"


curl -v -X POST \
  https://slack.com/api/apps.manifest.update \
  -H 'Authorization: Bearer '$SLACK_USER_TOKEN \
  -H 'Content-Type: application/json; charset=utf-8' \
  -d '{
        "app_id": "'$SLACK_APP_ID'",
        "manifest": {
          "features": {
            "interactivity": {
              "is_enabled": true,
              "request_url": "'$INTERACTIVITY_URL'"
            }
          }
        }
      }'

#cd ../remediate-agent
#oc new-project remediate-agent
#oc apply -f all-in-one.yaml -n remediate-agent