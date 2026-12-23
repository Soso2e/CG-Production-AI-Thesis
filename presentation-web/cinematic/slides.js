window.SLIDES = [
  [
    "Opening",
    "Where can AI help?",
    "Requirement-adaptive AI assistance in CG production",
    "opening",
    [
      [
        "Start with the tool",
        "A language model can interpret a request.",
        "Language model"
      ],
      [
        "Pull back to the artist",
        "Where does it fit in a real production workflow?",
        "Where can AI help?"
      ],
      [
        "Reframe the question",
        "The two case studies changed what I wanted AI to be responsible for.",
        "What should we let AI do?"
      ]
    ]
  ],
  [
    "Motivation",
    "Why are players concerned about AI?",
    "Survey of 1,799 players · Quantic Foundry",
    "survey",
    [
      [
        "Read the survey",
        "85.4% of respondents had a negative attitude. The 62.7% who were very negative are part of that group."
      ],
      [
        "Change the question",
        "Could AI support the people making content instead of making it for them?",
        "Motivation, not evidence of acceptance."
      ]
    ]
  ],
  [
    "Scope",
    "Support production, not creative decisions",
    "Two different ways to use AI",
    "contrast",
    [
      [
        "Draw the distinction",
        "Making character artwork is different from checking a mesh against a production requirement.",
        "Create artwork",
        "Check a mesh"
      ],
      [
        "Keep the risk in view",
        "A check can miss an error. An optimization can damage an important shape.",
        "Missed error",
        "Lost detail"
      ],
      [
        "Research questions",
        "Can support be acceptable, verifiable, and artist-controlled?",
        "Scope · Responsibility",
        "System integration"
      ]
    ]
  ],
  [
    "Research design",
    "Separate responsibility before testing it",
    "From everyday requests to technical conditions",
    "list",
    [
      [
        "Working hypothesis",
        "The LLM interprets; the engine executes; the artist approves. The case studies test where this split helps.",
        "Language / execution / control"
      ],
      [
        "01 · Scope",
        "What kind of support might players accept?",
        "Player acceptance"
      ],
      [
        "02 · Responsibility",
        "What should the LLM handle, and what should the engine handle?",
        "LLM vs. engine"
      ],
      [
        "03 · Control",
        "Can artists control a system that combines those roles?",
        "Artist control"
      ],
      [
        "Two technical cases",
        "Validation and mesh optimization test different parts of the problem.",
        "AssetChecker / LOD"
      ]
    ]
  ],
  [
    "Case A",
    "From a request to an asset check",
    "AssetChecker · Autodesk Maya",
    "flow",
    [
      [
        "Artist request",
        "A character mesh must stay below a triangle limit.",
        "Request",
        "Character mesh under the limit"
      ],
      [
        "Generate a rule",
        "The LLM drafts a validation rule for that requirement.",
        "LLM",
        "Draft a validation rule"
      ],
      [
        "Run it on the scene",
        "A separate engine executes the check. Does the rule test what was requested?",
        "Engine",
        "Inspect the scene"
      ]
    ]
  ],
  [
    "Finding A",
    "A check can pass without checking the right thing",
    "False success · AssetChecker",
    "false",
    [
      [
        "What the tool reported",
        "The generated check ran without an error and reported a pass."
      ],
      [
        "What it missed",
        "V-02 skipped real meshes: two expected naming mismatches, zero reported issues. V-09 was another example."
      ],
      [
        "How often we saw it",
        "4 of 10 reviewed saved definitions, not 4 of 10 generation attempts."
      ]
    ]
  ],
  [
    "Case B",
    "Which details should a mesh keep?",
    "Intent-aware level of detail (LOD)",
    "mesh",
    [
      [
        "Start with the use case",
        "A close-up may need more detail around the face than a distant shot."
      ],
      [
        "Turn intent into settings",
        "In the proposed design, the LLM suggests priority settings; it does not simplify the mesh."
      ],
      [
        "Reduce with a geometry engine",
        "The engine uses the settings to choose what geometry to retain."
      ]
    ]
  ],
  [
    "Finding B",
    "Better geometry is not proof of better understanding",
    "Two separate LOD experiments",
    "lod",
    [
      [
        "Compare at the same target",
        "Semantic QEM slightly improved silhouette and surface error over standard QEM; Maya polyReduce was much faster and had lower overall surface error."
      ],
      [
        "Change a region’s priority",
        "A separate UV-sphere test at LOD2: 37.1% vs 82.8% of region vertices retained."
      ],
      [
        "Keep the claim narrow",
        "The important region was selected by hand. This did not test whether an LLM understood the artist."
      ]
    ]
  ],
  [
    "Synthesis",
    "Give each part a job we can check",
    "From flexible generation to clear responsibility",
    "flow",
    [
      [
        "The artist",
        "Decides what matters and what must not change.",
        "Artist",
        "Set the requirement"
      ],
      [
        "The language model",
        "Interprets the request and connects it to the right existing tool.",
        "LLM",
        "Interpret and route"
      ],
      [
        "The specialized engine",
        "Does the technical work. Compare its settings and result with the original request.",
        "Engine",
        "Execute; verify against the request"
      ]
    ]
  ],
  [
    "System",
    "MayaAgent connects artists to existing tools",
    "A single interface inside Autodesk Maya",
    "flow",
    [
      [
        "Ask in natural language",
        "The artist describes the task instead of choosing a tool up front.",
        "Request",
        "Describe the task"
      ],
      [
        "Select an existing function",
        "The LLM interprets the request and chooses from tools already available.",
        "MayaAgent",
        "Select a known function"
      ],
      [
        "Use the tool",
        "For example, an asset check or a mesh optimization. No new operation needs to be generated each time.",
        "Maya tools",
        "Validation / mesh optimization"
      ]
    ]
  ],
  [
    "Safety",
    "Make decisions visible before acting",
    "Controlled assistance · MayaAgent",
    "flow",
    [
      [
        "Separate reads from edits",
        "Inspecting a scene is not the same as changing it.",
        "Inspect",
        "Read-only investigation"
      ],
      [
        "Review when required",
        "Show the artist the proposed change before applying it.",
        "Approve",
        "Review the plan"
      ],
      [
        "Check the outcome",
        "Verify the result. Supported operations provide Undo.",
        "Verify",
        "Check and undo where supported"
      ],
      [
        "Stop if information is missing",
        "Do not continue by guessing a required condition.",
        "Stop",
        "Ask for the missing condition"
      ]
    ]
  ],
  [
    "Evaluation",
    "Test behavior, not productivity",
    "Three MayaAgent evaluation scenarios",
    "list",
    [
      [
        "Scenario 1",
        "Read-only investigation.",
        "Read-only"
      ],
      [
        "Scenario 2",
        "One operation that required approval.",
        "Single operation"
      ],
      [
        "Scenario 3",
        "A multi-tool task also tests whether the system stops when it cannot proceed. No time or productivity comparison.",
        "Multiple tools"
      ]
    ]
  ],
  [
    "Results",
    "Stopping safely is not completing the task",
    "What MayaAgent demonstrated, and what it didn’t",
    "results",
    [
      [
        "Demonstrated",
        "Read-only investigation and one approved operation worked in a limited scope. An Undo was recorded."
      ],
      [
        "Stopped",
        "The multi-tool run stopped because required LOD conditions were missing, even after approval."
      ],
      [
        "Separate evidence",
        "179 automated tests evaluated implementation, not 179 production tasks in Maya."
      ]
    ]
  ],
  [
    "Reflection",
    "From “Where?” to “What responsibility?”",
    "What changed through the research",
    "contrast",
    [
      [
        "At the start",
        "I prioritized flexibility: turning more requests into settings.",
        "Where can AI help?",
        "Flexible requests"
      ],
      [
        "After the case studies",
        "The survey motivated the scope; the tool studies changed the design. Neither established acceptance or production readiness.",
        "What should AI do?",
        "Verifiable control"
      ]
    ]
  ],
  [
    "Conclusion",
    "Connect artist intent to reliable tools",
    "Keep the important decisions with the artist",
    "flow",
    [
      [
        "Main conclusion",
        "AI interprets requests. Specialized tools execute. Artists retain control over important decisions.",
        "Artist / LLM / Engine",
        "Keep the boundary visible"
      ],
      [
        "Next steps",
        "Study player acceptance, measure artist benefit, and test complete multi-tool workflows.",
        "Future work",
        "Acceptance / productivity / workflows"
      ],
      [
        "Thank you",
        "Questions?",
        "Discussion",
        "Thank you for listening"
      ]
    ]
  ]
];
