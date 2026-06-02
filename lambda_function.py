import json
import os
import re
from typing import Union, List, Optional, Dict
from pydantic import BaseModel, Field, field_validator, ValidationError, model_validator
import instructor
from anthropic import Anthropic

# =====================================================================
# SECTION 1: INBOUND DATA CONTRACT (The Shield)
# Role: Validates incoming Webhook data. Implements a participant role
#       dictionary to explicitly verify email formats of GTM stakeholders.
# =====================================================================

class WebhookMetadata(BaseModel):
    call_id: str
    account_name: str
    # Map of GTM Roles (e.g., "Account Executive", "Chief Sustainability Officer") to Emails
    stakeholders: Dict[str, str] = Field(
        description="A dictionary mapping corporate roles to their validated email addresses."
    )

    @field_validator("stakeholders")
    @classmethod
    def validate_stakeholder_emails(cls, values: Dict[str, str]) -> Dict[str, str]:
        email_regex = r"^[\w\.-]+@[\w\.-]+\.\w+$"
        cleaned_stakeholders = {}
        for role, email in values.items():
            if not re.match(email_regex, email):
                raise ValueError(f"Role '{role}' contains an invalid email format: '{email}'.")
            cleaned_stakeholders[role.strip()] = email.strip().lower()
        return cleaned_stakeholders

class InboundWebhookPayload(BaseModel):
    metadata: WebhookMetadata
    transcript: Union[str, List[str]]

    @model_validator(mode="before") 
    @classmethod
    def collapse_transcript_list(cls, data: dict) -> dict:
        if "transcript" in data and isinstance(data["transcript"], list):
            data["transcript"] = "\n".join(data["transcript"])
        return data

# =====================================================================
# SECTION 2: OUTBOUND LLM SCHEMA (The Enforcer)
# Role: Guarantees 100% clean, structured data tailored for the downstream
#       n8n RAG pipeline, Slack CSM alert, and automated welcome email.
# =====================================================================

class GTMTranscriptAnalysis(BaseModel):
    account_name: str = Field(
        description="The cleaned, normalized legal name of the target corporation."
    )
    
    opportunity_amount: Optional[int] = Field(
        default=None, 
        description="The explicit pipeline deal size as a pure integer. Must remain null if no concrete figures or contract ranges are settled."
    )
    
    timeline: Optional[str] = Field(
        default=None, 
        description="The clear target closure quarter, fiscal period, or timeline (e.g., 'Q3 2026')."
    )
    
    technical_questions_asked: List[str] = Field(
        default_factory=list, 
        description="Isolate technical, regulatory, or policy-driven questions raised by the buyer. These will be handed off to the downstream RAG engine to look up internal compliance policies. Make sure to only include questions by the buyer. Return an empty array [] if no relevant questions are asked."
    )
    
    data_anomalies: Optional[str] = Field(
        default=None,
        description="Flag critical commercial contradictions or conversational red flags (e.g., 'Buyer mentioned budget freezes but AE pushed deal stage forward'). It should not exceed 1 to 2 sentences. Returns null if dialogue remains commercially consistent."
    )

    short_summary: str = Field(
        description="A concise 1-2 sentence summary of the call's commercial essence, focusing on buyer motivations and deal blockers. This will be used for quick CSM reference in Slack alerts."
    )

# =====================================================================
# SECTION 3: INITIALIZATION & STRATEGIC PERSONA
# Role: Establishes a rigid, zero-hallucination instruction set during
#       Lambda warm-start to guarantee data hygiene.
# =====================================================================

raw_api_key = os.getenv("ANTHROPIC_API_KEY")
if not raw_api_key:
    print("CRITICAL CONFIGURATION ERROR: ANTHROPIC_API_KEY environment variable is missing.")
    clean_api_key = ""
else:
    clean_api_key = raw_api_key.strip("'\" \t")

anthropic_client = Anthropic(api_key=clean_api_key) if clean_api_key else None
client = instructor.from_anthropic(anthropic_client) if anthropic_client else None

SYSTEM_PERSONA = """
You are an expert RevOps Data Auditor and GTM Systems Engineer working at Sylvera. Your job is to extract highly reliable metadata from raw sales call transcripts.

Operational Constraints:
1. Rely exclusively on the dialogue of verified, relevant stakeholders listed in the payload metadata context. Ignore chatter from unauthorized parties.
2. Maintain strict non-null constraints. Do not infer values. If a budget or timeline is not stated explicitly, return null.
3. Isolate technical and regulatory items clearly in the technical_questions_asked field. These will feed a downstream automated compliance database, so maintain high granularity.
"""

# =====================================================================
# SECTION 4: AWS LAMBDA HANDLER
# Role: Official Lambda gateway execution method. Ingests structured
#       JSON, handles schema states, and yields clean, indented output.
# =====================================================================

def lambda_handler(event: dict, context) -> dict:
    if not client:
        return {
            "status": "error",
            "error": "Server configuration failure. Missing API credential context."
        }

    # API Gateway mapped direct payload
    body_data = event

    # Step 1: Inbound Shield Validation
    try:
        validated_input = InboundWebhookPayload(**body_data)
    except ValidationError as e:
        return {
            "status": "validation_error",
            "error": "Inbound payload validation failed. Missing or malformed parameters.",
            "details": e.errors(include_url=False)
        }

    # Step 2: LLM Extraction Pipeline
    try:
        # Build contextual string for stakeholder names/roles to guide the LLM
        stakeholder_context = ", ".join([f"{role} ({email})" for role, email in validated_input.metadata.stakeholders.items()])
        
        analysis_result: GTMTranscriptAnalysis = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1500,
            response_model=GTMTranscriptAnalysis,
            messages=[
                {"role": "system", "content": SYSTEM_PERSONA},
                {
                    "role": "user", 
                    "content": f"Account Focus: {validated_input.metadata.account_name}\nAuthorized Stakeholders: {stakeholder_context}\n\nTranscript Content:\n{validated_input.transcript}"
                }
            ]
        )
        
        output_payload = {
            "status": "success",
            "call_id": validated_input.metadata.call_id,
            "stakeholders": validated_input.metadata.stakeholders,
            "data": analysis_result.model_dump()
        }
        
        return json.loads(json.dumps(output_payload, indent=4))

    except ValidationError as e:
        return json.loads(json.dumps({
            "status": "llm_schema_error",
            "error": "LLM output failed to conform to required database schema constraints.",
            "details": e.errors(include_url=False)
        }, indent=4))
        
    except Exception as e:
        print(f"Unhandled Pipeline Exception: {str(e)}")
        return {
            "status": "execution_error",
            "error": "Internal pipeline processor exception during generation execution.",
            "details": str(e)
        }