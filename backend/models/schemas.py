from pydantic import BaseModel, Field
from typing import List, Literal, Optional, Any, Dict

ConfidenceLevel = Literal["High", "Medium", "Low"]
SeverityLevel = Literal["Low", "Medium", "High", "Critical"]
RiskLevel = Literal["Low", "Medium", "High", "Safety Critical"]

class SourceSupport(BaseModel):
    source: str = Field(description="The name of the source document")
    chunk_id: str = Field(description="The specific chunk ID where evidence was found")
    quote: Optional[str] = Field(None, description="Direct quote supporting the claim")

class Issue(BaseModel):
    id: str = Field(description="Unique ID, e.g., ISSUE-001")
    severity: SeverityLevel
    description: str
    suggested_resolution: Optional[str] = None

# Elicitation
class ElicitedRequirement(BaseModel):
    id: str = Field(description="Candidate requirement ID, e.g., REQ-001 or CR-001")
    description: str = Field(description="Statement of the extracted candidate requirement")
    risk_classification: RiskLevel
    source_support: List[SourceSupport]

class ElicitationOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    requirements: List[ElicitedRequirement] = Field(description="Exactly 3 to 4 core candidate requirements.")
    open_questions: List[str]
    confidence: ConfidenceLevel

# Analysis
RequirementType = Literal["Functional", "Non-Functional", "Constraint", "Assumption"]

class ClassifiedRequirement(BaseModel):
    id: str = Field(description="Requirement ID. MUST preserve the incoming requirement ID (e.g., REQ-001) from previous pipeline stages.")
    type: RequirementType = Field(description="Classification: Functional, Non-Functional, Constraint, or Assumption")
    description: str
    classification_rationale: Optional[str] = Field(None, description="Brief rationale explaining why this requirement is classified as Functional, Non-Functional, Constraint, or Assumption.")
    risk_classification: RiskLevel

class AnalysisOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    classified_requirements: List[ClassifiedRequirement] = Field(default_factory=list, description="Requirements classified into Functional, Non-Functional, Constraint, or Assumption. Exactly 3 to 4 items per category or total.")
    issues: List[Issue]
    risks_and_assumptions: List[str]
    recommendations: List[str]
    confidence: ConfidenceLevel

# Specification
class FormalRequirement(BaseModel):
    id: str = Field(description="e.g., SYS-REQ-001 for System level or SW-REQ-001 for Software level")
    level: Literal["System", "Software"] = Field(default="System", description="ISO 29148 level: System (SyRS) or Software (SRS)")
    allocated_from: Optional[str] = Field(None, description="For Software requirements, the parent System Requirement ID (e.g. SYS-REQ-001) this software requirement derives from/allocates.")
    requirement_text: str = Field(description="Must use INCOSE / ISO 29148 compliant 'shall' statement")
    verification_method: str = Field(description="Verification approach, e.g. Inspection, Analysis, Demonstration, Test, or Simulation")
    acceptance_criteria: List[str] = Field(default_factory=list, description="Measurable, testable conditions or pass/fail criteria defining when the requirement is satisfied")
    is_derived: bool = Field(default=False, description="True if requirement is derived from domain engineering analysis rather than explicit text")
    classification: Optional[RequirementType] = Field(default="Functional", description="Requirement classification (Functional, Non-Functional, Constraint, or Assumption) retrieved from the Analysis Agent's classified requirements type.")
    risk_classification: RiskLevel
    source_support: List[SourceSupport] = Field(default_factory=list)
    confidence: ConfidenceLevel

class PDDLDomainFile(BaseModel):
    """Structured representation of a PDDL 2.1 domain file."""
    domain_name: str = Field(description="The PDDL domain name, e.g. 'robot-navigation'")
    requirements: List[str] = Field(description="PDDL requirement flags, e.g. [':strips', ':typing']")
    types: str = Field(description="Raw content of the :types block")
    predicates: str = Field(description="Raw content of the :predicates block")
    actions: List[str] = Field(description="Each PDDL :action block as a separate string")
    raw_pddl: str = Field(description="Complete, syntactically valid PDDL 2.1 domain file as a single string, ready to save as a .pddl file")

class PDDLProblemFile(BaseModel):
    """Structured representation of a PDDL 2.1 problem file."""
    problem_name: str = Field(description="The PDDL problem name, e.g. 'robot-nav-scenario-1'")
    domain_ref: str = Field(description="The domain name this problem references")
    objects: str = Field(description="Raw content of the :objects block")
    init: str = Field(description="Raw content of the :init block describing the initial state")
    goal: str = Field(description="Raw content of the :goal block describing the target state")
    raw_pddl: str = Field(description="Complete, syntactically valid PDDL 2.1 problem file as a single string, ready to save as a .pddl file")

class SpecificationOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    system_requirements: List[FormalRequirement] = Field(default_factory=list, description="ISO/IEC/IEEE 29148:2018 System Requirements Specification (SyRS). Exactly 3 to 4 core items (SYS-REQ-001 to SYS-REQ-004).")
    software_requirements: List[FormalRequirement] = Field(default_factory=list, description="ISO/IEC/IEEE 29148:2018 Software Requirements Specification (SRS). Exactly 3 to 4 items (SW-REQ-001 to SW-REQ-004) allocated from SyRS.")
    missing_information: List[str] = Field(default_factory=list)
    compliance_notes: str
    confidence: ConfidenceLevel

    @property
    def formal_requirements(self) -> List[FormalRequirement]:
        """Dynamic combined list of System and Software requirements."""
        return self.system_requirements + self.software_requirements

class PDDLOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response containing PDDL code blocks.")
    pddl_domain: PDDLDomainFile
    pddl_problem: Optional[PDDLProblemFile] = None
    planning_assumptions: List[str] = Field(default_factory=list, description="Assumptions made about the planning domain or state transitions")
    confidence: ConfidenceLevel

# Traceability
class TraceLink(BaseModel):
    id: str = Field(description="e.g., TRACE-001")
    source: str = Field(description="Source artifact, e.g. User Need, SYS-REQ-001, or SW-REQ-001")
    target: str = Field(description="Target artifact, e.g. SYS-REQ-001, SW-REQ-001, or TEST-001")
    relationship_type: Literal["derives_from", "refines", "depends_on", "satisfies", "conflicts_with", "related_to", "allocates_to", "verified_by"]
    evidence: str
    confidence: ConfidenceLevel

class Dependency(BaseModel):
    id: str = Field(description="e.g., DEP-001")
    requirement: str
    depends_on: str
    impact_if_changed: str

class ParentChildHierarchy(BaseModel):
    parent: str
    children: List[str]

class DownwardTraceItem(BaseModel):
    user_need: str = Field(description="Stakeholder/User Need statement or ID")
    system_requirement: str = Field(description="System Requirement ID, e.g. SYS-REQ-001")
    software_requirements: List[str] = Field(default_factory=list, description="Derived Software Requirement IDs, e.g. ['SW-REQ-001', 'SW-REQ-002']")
    verification_artifacts: List[str] = Field(default_factory=list, description="Verification / Test Artifact IDs, e.g. ['TEST-001', 'SIM-001']")

class TraceabilityOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    trace_links: List[TraceLink]
    parent_child_hierarchies: List[ParentChildHierarchy] = Field(description="List of parent to children mappings")
    downward_traceability_matrix: List[DownwardTraceItem] = Field(default_factory=list, description="ISO 29148 downward traceability chain from User Need -> SyRS -> SRS -> Verification Artifact")
    dependencies: List[Dependency]
    coverage_gaps: List[str]
    confidence: ConfidenceLevel

# Validation
class ValidationResult(BaseModel):
    id: str = Field(description="Requirement ID being validated")
    requirement_text: str
    status: Literal["Valid", "Needs Revision", "Invalid", "Insufficient Context"]
    correctness: str
    completeness: str
    consistency: str
    clarity: str
    atomicity: str
    verifiability: str
    feasibility: str
    traceability: str
    issues_identified: List[Issue]
    source_support: List[SourceSupport] = Field(default_factory=list, description="Preserved source documents and chunk IDs for evidence")
    recommended_fix: Optional[str] = None
    ready_for_downstream: bool
    confidence: ConfidenceLevel

class ValidationOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    validation_results: List[ValidationResult] = Field(description="Evaluation of the 3 to 4 core requirements.")
    cross_requirement_issues: List[str]
    validation_gaps: List[str]
    final_assessment: Literal["acceptable", "acceptable with revisions", "not acceptable", "impossible to validate with current context"]

# Impact
class DirectImpact(BaseModel):
    id: str = Field(description="e.g., IMP-001")
    affected_item: str
    item_type: Literal["Requirement", "Subsystem", "Interface", "Constraint", "Document", "Test", "Trace Link"]
    impact_description: str
    severity: SeverityLevel
    source_support: List[SourceSupport]
    confidence: ConfidenceLevel

class IndirectImpact(BaseModel):
    id: str = Field(description="e.g., IMP-002")
    affected_item: str
    impact_path: str
    impact_description: str
    severity: SeverityLevel
    source_support: List[SourceSupport]
    confidence: ConfidenceLevel

class ImpactOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
    proposed_change_type: Literal["Add", "Modify", "Remove", "Clarify", "Unknown"]
    direct_impacts: List[DirectImpact]
    indirect_impacts: List[IndirectImpact]
    risks: List[str]
    unknowns: List[str]
    recommended_actions: List[str]
    confidence: ConfidenceLevel

# General
class GeneralOutput(BaseModel):
    summary: str
    response_markdown: str = Field(description="The complete, human-readable markdown response exactly as requested in the system prompt.")
