# FGAR engine: technical description

Confidential working document. If you intend to seek patent protection, consult a patent attorney before sharing it. Nothing here claims that the method is novel or patentable.

## Implementations
* `backend/app/fgar/engine.py`: Python, used by the API and the test suite.
* The web client contains the same engine in JavaScript for instant interaction.
* `backend/tests/test_equivalence.py` checks that both give identical states, resolutions, evaluation counts and search results on the sample projects and on random graphs.
* `backend/app/fgar/salvage.py`: the Salvage Matcher (reverse FGAR), with the same logic as the web client's `salvage.js`; `backend/tests/test_salvage.py` checks that both return identical results.
* `backend/tests/test_parser.py` checks that the offline project parser gives the web client's extraction for every reference text, in English and Arabic.

## Data structures
A directed graph whose edges point from a dependent node to what it depends on.
Nodes: FUNCTION (mandatory or optional), COMPONENT (one capability, a quantity), RESOURCE (a catalog item in the configuration), CONSTRAINT (budget, deadline).
Edges: REQUIRES (function to component), DEPENDS_ON hard or soft (function to function), IMPLEMENTED_BY (component to resource), NEEDS with a tag (resource to each member that supplies an interface or service), BOUNDS (constraint to component).
A resource lists `provides` (capability to the extra requirements that role adds) and `requires` (always needed). Each evaluated node carries a state, a resolution flag, the rule applied, a structured reason and a watch list of resource statuses it read.

## Rules
R1 Availability. R2 Interface support. R3 Implementation. R4 Substitution and gap absorption: before a component failure spreads, alternatives are classified DIRECT, CONDITIONAL or INCOMPATIBLE from statuses alone; a usable alternative or a restorable supporting resource makes the failure resolvable and the gap stops at the directly dependent functions. R5 Functional coverage (FULL, AT_RISK, PARTIAL, UNCOVERED). R6 Dependency inheritance (hard: UNCOVERED or BLOCKED gives BLOCKED, PARTIAL gives PARTIAL; soft: UNCOVERED or BLOCKED gives PARTIAL; AT_RISK never propagates). R7 Cycles: strongly connected units are evaluated together from an optimistic start until stable. R8 Change cut-off. R9 Watch lists.
Validation: V1 availability, V2 compatibility, V3 mandatory coverage, V4 budget, V5 deadline, V6 capability integrity. Invalid configurations are never ranked.

## Incremental update
Tarjan's algorithm orders strongly connected units dependencies first; that order is each node's rank. After a status change, the changed resources and the nodes whose watch lists include them enter a priority queue keyed by rank, so each unit is evaluated once after all of its changed inputs. A node whose state and resolution do not change stops the walk. Because alternative checks read only statuses and every read is recorded, the incremental result equals a full recomputation; every event in the web client and the API reports this check.

## Configuration generation and ranking
Adaptive mode frees only components that are not satisfied; global mode frees all of them. Domains are the available providers ordered by owned items, cost, lead time and confidence. Up to 1,500 combinations are enumerated exhaustively; larger spaces use beam search (width 80). A requirement closure adds supporting resources for missing tags. Every candidate is rebuilt as a graph and validated. Valid candidates are scored on cost, time, coverage, compatibility, confidence and stability with adjustable weights, and each ranking is explained.

## Every kind of project
The engine never depended on a field: a project is functions, the components they need and the catalog items that provide them. Catalog version 2 widens the vocabulary from campus IoT monitoring to devices, software, mobile apps, AI and data, robotics, health, agriculture, homes, security, assistive technology and mechanical design.
* Vocabulary: 100 tags (81 capabilities and 19 interfaces), for example `distance_sensing`, `rfid_identification`, `robot_chassis`, `battery_power`, `cad_model`, `web_frontend`, `backend_api`, `records_db`, `user_auth`, `mobile_app`, `chat_assistant`, `prediction_model`, `simulation_model`, and the interfaces `web_hosting`, `training_compute` and `llm_host`.
* Catalog: 150 parts and services in 14 categories (92 added in version 2 and 2 in version 3, marked `since`), from sensors, motor drivers, batteries and 3D printing to hosting, databases, sign-in services, app frameworks, language models and datasets. Software and AI services are costed like parts: their price, delivery or approval time and integration effort enter V4 and V5 like any component.
* Fields and examples: 15 fields with 17 example projects, 12 of them new (attendance, delivery robot, wearable health monitor, campus app, course assistant, irrigation, lab access control, smart cane, robotic arm, demand forecasting, lost-and-found platform, smart dorm room). Each one is valid at its baseline and offers alternatives when a part fails.
* Compatibility: new parts provide only new capabilities and interfaces, and original parts only gained new capability keys that no original project uses. For the five original projects every engine result is therefore unchanged: global reconfiguration (valid and rejected counts, top ten signatures and scores), every single-part failure with adaptive reconfiguration, the sample study, the ten validation scenarios with their precision and recall, and the Salvage Matcher's status, mode and savings. A saved catalog keeps every edit; on load (web client) and at server start it only gains the parts added after its version, the version-2 keys of original parts and the new categories. Version 3 adds speech recognition inside web pages and mobile apps.

### Offline parser for every field
The parser reads English and Arabic with keyword rules, then composes functions:
1. Matching. 32 capability term lists and 45 feature lists (devices, power, fabrication, web, mobile, back end, records, files, maps, chat, speech, vision, fall detection, prediction, simulation, games, desktop) are matched after Arabic normalisation.
2. Overlap rules, applied in order. A match is dropped when another explains the same words better, unless a listed term shows both are meant: body temperature is not room temperature, soil moisture is not air humidity, ultrasonic parking sensors are not obstacle sensors, photos uploaded to an app are files rather than a camera, a solar panel is not energy metering, a fingerprint door does not imply a door sensor, and meter readings in a forecasting text are data rather than new sensors.
3. Composition. With only the original vocabulary the output is exactly the first version's: sensing, acquisition, transmission, time-series storage, dashboard, alerts, actuation, display, anomaly detection and vision, in that order. Devices then add motion, sound, power and enclosures; a project with no device gets no microcontroller or radio link; app features add a back end, records, sign-in, files and a web or mobile interface; Bluetooth with a phone app routes data through the phone; AI features add the data, the model or the assistant.
4. Field suggestion. Each field scores its matched terms plus one vote from each matched capability or feature that points to it; application areas win ties over the technique (an irrigation system with an app stays in agriculture).
On 70 reference texts (36 varied student descriptions and the 34 descriptions of the example projects in both languages), every extraction produced at least one valid configuration with the engine.

## After global discovery: a feature none of the found works uses
Global discovery lists similar work (university projects, papers, patents, open-source projects and products), each tagged with the engine's capabilities. The novelty finder then:
1. Verdict. The closest work is the one that covers the largest share of the project's capabilities: 60% or more means the idea already exists, 30% or more that it is close.
2. What the found works already do. Each work's capabilities are the ones discovery tagged plus the ones the offline parser reads in its own title, summary and keywords; the union keeps the check conservative.
3. Candidates. A reviewed library of 22 differentiating features is written in the same vocabulary (prediction, anomaly detection, a chat assistant, voice commands, spoken alerts, a mobile app, a live map, location, solar power, offline logging, tamper alarm, on-device vision, QR codes, cards, vibration, automatic actuation, a web portal, a digital twin, air quality, a touch screen, fall detection, Bluetooth). A feature is offered only when the project does not have it and has what it builds on.
4. Novelty. A feature counts as unused when none of the found works has any of its defining capabilities.
5. FGAR check. The project is extended with the feature's function and components, and an adaptive reconfiguration keeps every satisfied component as it is and searches only the new ones; the cheapest valid configuration gives the added cost, the added days and the new parts. When only the budget or the deadline blocks it, the result states what it would need.
6. Ranking: unused features first, then those within budget and deadline, then those that fit the project's field, then the stronger ones, then the cheaper and faster ones.
Adding a feature puts its function, components and configuration into the project (and into the original design, so a reset keeps it) and records it in the history and the report. Optional AI suggestions are limited to the same vocabulary and go through the same novelty and engine checks. The comparison covers only the works found in that search: it is not a novelty or patentability opinion.

## Reverse matching: the Salvage Matcher
The forward engine starts from a project and searches for parts. The Salvage Matcher starts from an unwanted device and asks which projects its parts make cheaper, faster or possible.
1. Teardown map. A reviewed library describes each device as one or more harvest modes (for example a laptop kept whole as a host, or taken apart), and each mode as modules. A module states the capabilities it provides in the engine's own vocabulary, the interface tags it needs, what must still be bought to use it (cost and delivery time), the effort, the skill and a hazard level. Items outside the library can be described by an AI model, but its answer is accepted only within the same vocabulary; unknown capabilities and tags are discarded and its modules start with low confidence.
2. Safety gate. Some items are never decomposed (microwave ovens, tube screens, mercury lamps). Others ask one question before anything is shown (ionisation smoke detectors, swollen lithium batteries, adapters that are not 12 V). Modules rated dangerous are offered to the engine only when the student states that a technician supervises the work, and broken modules are never offered. Items that may hold personal data carry a data-wipe instruction.
3. Salvaged resources. Every offered module becomes an engine resource whose cost is only what must still be bought to use it, whose lead time is that purchase's delivery time, whose confidence depends on its tested condition, and which carries a stock (the number of physical units available).
4. Two engine runs per project. The engine reconfigures each project globally on the catalog alone and again with the salvaged resources added. The reference is the student's current configuration when it is valid, otherwise the cheapest valid catalog-only configuration, so savings are measured against the best the catalog can already do, not against an expensive baseline.
5. Selection. Configurations that need more units of a salvaged resource than its stock are rejected. Among the remaining valid configurations (the reference is always included, so savings are never negative) the matcher chooses the cheapest; equal costs are broken by more reused components, then by more supporting roles, then by fewer days. It also reports the most circular alternative when one reuses more components, with its extra cost.
6. Explanation. For every module it reports the components it covers, or why it was not used: a valid design could use it but costs more (with the difference), the project needs more units than the student has, no valid design could satisfy its needs, or the project does not need what it provides.
Harvest modes of one device exclude each other: each mode is matched separately and the better one is reported per project. A project created from a result carries its salvaged resources; the client and the server merge them into the catalog for that project only, after checking that every capability and tag already exists in the catalog, so stored projects cannot introduce new vocabulary.

## Established techniques and designed mechanisms
Established and reused: typed directed graphs, Tarjan strongly connected components, priority-queue propagation with change cut-off, fixed-point iteration, backtracking, beam search and requirement closure, weighted-sum ranking.
Designed for this implementation: resolution-aware gap absorption (R4), role-conditioned requirements, status watch lists that keep incremental alternative checks equal to full recomputation (R9), optimistic evaluation of cycles over a five-level functional severity order (R7), adaptive search limited to unsatisfied components with a stability objective, bilingual explanations built from rule identifiers, and the Salvage Matcher's reverse use of the engine: harvest modes that exclude each other, salvaged resources costed by what must still be bought and limited by stock, a catalog-only reference that keeps savings non-negative, cheapest-then-most-reused selection with an explained reason for every unused module, and a safety gate that decides what the engine may see.
Listing them separately is not a claim of novelty; that requires a professional prior-art search.

## Experiments
Run them yourself: `cd backend && pytest` and `python scripts/benchmark.py`. The web client's Validation lab runs the same scenarios in the browser.
Measured in the build environment on 4 November 2026 (Python engine, median of 15 trials, one resource made unavailable per trial):

| Functions | Nodes | Nodes re-evaluated (mean) | Incremental ms | Full ms | Identical |
|---|---|---|---|---|---|
| 25 | 89 | 20.5 | 0.322 | 0.393 | 15/15 |
| 50 | 175 | 7.1 | 0.052 | 0.339 | 15/15 |
| 100 | 345 | 6.7 | 0.091 | 0.775 | 15/15 |
| 200 | 684 | 7.2 | 0.168 | 1.564 | 15/15 |

Timings depend on the machine; rerun the script on your server.

Salvage Matcher, measured in the build environment on 15 November 2026: the Python implementation returned the same status, references, chosen and alternative configurations, savings and per-module reasons as the JavaScript implementation in all 374 reference cases (every library item and harvest mode against the 17 example projects, two condition and supervision variants, and a parts-kit case with a stock limit). On the same cases savings were never negative, every chosen configuration passed V1 to V6 and no salvaged part was used beyond its stock. Matching the 17 library items that have mapped modules against the 17 example projects, in both harvest modes, took about 5 s in Node.js. Examples: an old laptop kept whole saves 17.5 OMR on the lab access control and on the robotic arm (it becomes the camera and the vision computer), and the chassis of a toy car saves 5.5 OMR on the delivery robot.

Novelty finder, measured on 16 November 2026: for each of the 17 example projects, with a found work copying it and another having a phone app and a prediction model, the copy was recognised as the existing idea, features already present or used were never offered as unused, every proposed feature gave a valid configuration within budget and deadline that kept all existing components, and the results were deterministic (2,850 checks, about 50 ms per project in Node.js).

Catalog version 2, measured on 15 November 2026: the five original projects gave identical results before and after (see Every kind of project). The sample study over all 17 projects ran in about 1 s in Node.js and the ten validation scenarios passed.

## Known limitations
Interfaces are matched across the whole configuration, not per physical device, and the engine does not model size or weight (it cannot tell that a lead-acid battery does not belong in a wearable). The offline parser is keyword-based: it can miss what a description implies without naming it, so every extraction is reviewed by the student before the graph is built. Alternative checks look one level ahead; the reconfiguration search gives the definitive answer. Duration is lead time plus sequential effort. Reference catalog prices are indicative until verified. The teardown library maps modules by hand; a module is assumed to work as described once tested, and the matcher does not model wear, firmware or mounting.
