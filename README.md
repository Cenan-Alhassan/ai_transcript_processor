# RevOps Auditor API (AWS Lambda)

An AWS Lambda function that ingests raw sales call transcripts, validates input with Pydantic, and uses Claude (via Instructor) to extract structured Go-To-Market (GTM) metadata. It helps enforce data hygiene for upstream CRM and revenue operations systems.

## Expected Input Structure

The endpoint expects an HTTPS `POST` request with a JSON payload in this format:

```json
{
  "metadata": {
    "call_id": "z_88392",
    "account_name": "Delta Airlines",
    "stakeholders": {
      "Account Executive": "sarah.sales@sylvera.com",
      "Chief Sustainability Officer": "jane.doe@delta.com"
    }
  },
  "transcript": [
    "Sarah Sales: Let's discuss Delta's procurement strategy.",
    "Jane Doe: We plan to buy $150000 worth of forestry credits."
  ]
}
```

> Note: `transcript` can be either a single string or an array of strings.

## Error Tracking & Anomaly Detection

This API combines pre-LLM validation via Pydantic with strict LLM prompting to catch bad data and surface anomalies.

### 1. Malformed Email (Pydantic Shield)

- Example: `"Account Executive": "sarah.sales-at-sylvera.com"`
- Impact: The API stops execution immediately and returns a validation error before calling the Anthropic API. This protects compute budget and prevents dirty data from entering the pipeline.

### 2. Unauthorized Stakeholder Chatter (Persona Constraint)

- Example: `Bob from IT: "Does your API support pagination?"`
- Impact: This question is omitted from `technical_questions_asked` because Bob is not listed in the `stakeholders` metadata.

### 3. Internal Representative Asking Questions (Persona Constraint)

- Example: `Sarah Sales: "Are you currently tracking your CORSIA compliance?"`
- Impact: Internal questions are excluded from the output. The LLM is prompted to extract only technical and regulatory questions raised by the buyer.

### 4. Retracted or Frozen Budgets (Strict Null Constraint & Anomaly Flag)

- Example: `Jane Doe: "We initially allocated $150000, but the board just froze all compliance budgets indefinitely."`
- Impact: `opportunity_amount` is forced to `null` to avoid inflating CRM forecasts, and `data_anomalies` flags that the buyer froze the budget despite mentioning an amount.

### 5. Off-Topic Conversations (Anomaly Flag)

- Example: `Jane Doe: "Did you see that ridiculous football game last night? I lost $50 betting on it."`
- Impact: If the call deviates significantly from commercial topics, the conversation is logged in `data_anomalies` to warn the CSM/RevOps manager that the call lacked GTM focus.
