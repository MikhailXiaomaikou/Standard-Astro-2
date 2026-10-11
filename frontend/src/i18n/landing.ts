import type { Lang } from "./index";

// Landing page (Observatory edition). Evidence-chain and result-tier copy
// must describe only what the backend does: claim_validator.py matches each
// numeric claim against current-turn tool output; the rest of the trail is
// recorded, not separately gated; chain_tier rules differ by runner, so the
// tier copy stays qualitative. Keep it in step with CLAUDE.md "Scientific
// invariants".
export const landingTranslations: Record<string, Record<Lang, string>> = {
  "home.ask.placeholder": {
    en: "Ask a cosmology question — e.g. how does DESI DR2 BAO constrain Ωm?",
    zh: "提出一个宇宙学问题，例如：DESI DR2 BAO 如何约束 Ωm？",
    fr: "Posez une question de cosmologie — p. ex. comment DESI DR2 BAO contraint-il Ωm ?",
    es: "Haga una pregunta de cosmología — p. ej. ¿cómo restringe DESI DR2 BAO a Ωm?",
  },
  "home.ask.submit": { en: "Ask assistant", zh: "询问助手", fr: "Demander", es: "Preguntar" },
  "home.ask.hint": {
    en: "Opens the assistant with your question ready to send.",
    zh: "打开 AI 助手，自动填入你的问题。",
    fr: "Ouvre l’assistant avec votre question prête à envoyer.",
    es: "Abre el asistente con su pregunta lista para enviar.",
  },
  "home.sky.hint": {
    en: "Move across the sky to trace a constellation",
    zh: "在星空中移动指针，连出星座",
    fr: "Parcourez le ciel pour tracer une constellation",
    es: "Recorra el cielo para trazar una constelación",
  },

  // Live instrument card
  "home.live.title": { en: "This installation", zh: "当前系统", fr: "Cette installation", es: "Esta instalación" },
  "home.live.api": { en: "Backend", zh: "后端服务", fr: "Backend", es: "Backend" },
  "home.live.focus": { en: "Research focus", zh: "研究方向", fr: "Domaine", es: "Enfoque" },
  "home.live.capabilities": { en: "Enabled capabilities", zh: "已启用功能", fr: "Fonctions actives", es: "Funciones activas" },
  "home.live.config_unavailable": {
    en: "Configuration could not be read. Capabilities are shown once the backend answers.",
    zh: "暂时无法读取设置。服务器恢复响应后，这里会显示可用功能。",
    fr: "Configuration illisible. Les fonctions s’afficheront quand le backend répondra.",
    es: "No se pudo leer la configuración. Las funciones aparecerán cuando el backend responda.",
  },
  "home.live.loading": { en: "Reading configuration…", zh: "正在读取配置…", fr: "Lecture de la configuration…", es: "Leyendo la configuración…" },
  "home.live.note": {
    en: "Read live from /health and /api/config.",
    zh: "实时读取自 /health 与 /api/config。",
    fr: "Lu en direct depuis /health et /api/config.",
    es: "Leído en vivo de /health y /api/config.",
  },
  "home.cap.research_tasks_enabled": { en: "Research tasks", zh: "研究任务", fr: "Tâches de recherche", es: "Tareas de investigación" },
  "home.cap.claim_audit_enabled": { en: "Claim audit", zh: "结论核查", fr: "Audit d’affirmation", es: "Auditoría de afirmaciones" },
  "home.cap.research_workspace_enabled": { en: "Research workspaces", zh: "科研工作区", fr: "Espaces de recherche", es: "Espacios de investigación" },
  "home.cap.arxiv_reader_enabled": { en: "arXiv reader", zh: "arXiv 阅读器", fr: "Lecteur arXiv", es: "Lector de arXiv" },
  "home.cap.union3_reproduction_enabled": { en: "Union3 reproduction", zh: "Union3 复现", fr: "Reproduction Union3", es: "Reproducción Union3" },
  "home.cap.evidence_pack_v2_enabled": { en: "Evidence pack v2", zh: "证据包 v2", fr: "Dossier de preuves v2", es: "Paquete de evidencias v2" },
  "home.cap.workflow_registry_v2_enabled": { en: "Workflow registry v2", zh: "工作流目录 v2", fr: "Registre de workflows v2", es: "Registro de flujos v2" },
  "home.cap.foundry_candidate_catalog_enabled": { en: "Workflow Foundry", zh: "工作流工厂", fr: "Workflow Foundry", es: "Workflow Foundry" },
  "home.cap.local_science_worker_enabled": { en: "Local science worker", zh: "本地计算节点", fr: "Nœud de calcul local", es: "Nodo de cálculo local" },

  "home.live.on": { en: "on", zh: "已启用", fr: "activé", es: "activado" },
  "home.live.off": { en: "off", zh: "未启用", fr: "désactivé", es: "desactivado" },
  "home.live.not_reported": { en: "not reported", zh: "未报告", fr: "non communiqué", es: "no informado" },
  "home.chain.pause": { en: "Pause tour", zh: "暂停轮播", fr: "Mettre la visite en pause", es: "Pausar el recorrido" },
  "home.chain.play": { en: "Resume tour", zh: "继续轮播", fr: "Reprendre la visite", es: "Reanudar el recorrido" },

  // Evidence chain
  "home.chain.eyebrow": { en: "Evidence chain", zh: "证据链", fr: "Chaîne de preuves", es: "Cadena de evidencia" },
  "home.chain.title": {
    en: "Every measured number has to come from this turn’s tools.",
    zh: "每个测量数值，都要有本轮工具输出作为依据。",
    fr: "Chaque valeur mesurée doit provenir des outils de ce tour.",
    es: "Cada valor medido debe provenir de las herramientas de este turno.",
  },
  "home.chain.lead": {
    en: "The assistant may state a measured value only when the same number appears in tool output from the current turn. The rest of the trail — the tool run, the registered dataset and its source — is recorded with the result so the value can be traced. Select a link to see what is recorded and what does not count.",
    zh: "AI 助手引用的测量数值，必须出现在本轮工具输出中。结果还会记录工具的运行情况、使用的已登记数据集及其来源，方便追溯。点击任一环节，可查看记录内容，以及哪些材料不能作为依据。",
    fr: "L’assistant ne peut énoncer une valeur mesurée que si le même nombre figure dans une sortie d’outil du tour courant. Le reste de la piste — l’exécution, le jeu de données enregistré et sa source — est consigné avec le résultat pour que la valeur reste traçable. Choisissez un maillon pour voir ce qui est consigné et ce qui ne compte pas.",
    es: "El asistente solo puede afirmar un valor medido cuando el mismo número aparece en la salida de herramientas del turno actual. El resto del rastro —la ejecución, el conjunto de datos registrado y su fuente— se registra con el resultado para que el valor pueda rastrearse. Elija un eslabón para ver qué se registra y qué no cuenta.",
  },
  "home.chain.records": { en: "Recorded", zh: "记录内容", fr: "Enregistré", es: "Se registra" },
  "home.chain.refuses": {
    en: "Does not count",
    zh: "不能作为依据",
    fr: "Ne compte pas",
    es: "No cuenta",
  },
  "home.chain.claim": { en: "Claim", zh: "数值表述", fr: "Affirmation", es: "Afirmación" },
  "home.chain.claim_body": {
    en: "A sentence that states a measured value — a posterior, a fit, a significance or a tension.",
    zh: "陈述测量数值的句子，例如后验估计、拟合结果、显著性或张力。",
    fr: "Une phrase qui énonce une valeur mesurée — postérieure, ajustement, significativité ou tension.",
    es: "Una frase que expresa un valor medido: posterior, ajuste, significancia o tensión.",
  },
  "home.chain.claim_records": {
    en: "Numeric claims in a reply are matched against tool output from the same turn; an unmatched number sends the reply back for rewriting or blocks it.",
    zh: "回复中的数值结论会与本轮工具输出逐一核对。找不到对应数值时，系统会要求重写回复，或阻止该回复发出。",
    fr: "Les affirmations chiffrées d’une réponse sont comparées aux sorties d’outil du même tour ; un nombre sans correspondance renvoie la réponse en réécriture ou la bloque.",
    es: "Las afirmaciones numéricas de una respuesta se cotejan con la salida de herramientas del mismo turno; un número sin correspondencia devuelve la respuesta para reescribirla o la bloquea.",
  },

  "home.chain.claim_refuses": {
    en: "Numbers that appear in no tool output from this turn — for example values recalled from earlier chats, pasted transcripts or user assumptions.",
    zh: "本轮工具输出中没有的数字，例如以前对话中提到的数值、粘贴记录中的数字，或用户假设的数值。",
    fr: "Des nombres absents de toute sortie d’outil de ce tour — par exemple des valeurs reprises d’anciennes conversations, de transcriptions collées ou d’hypothèses.",
    es: "Números que no aparecen en ninguna salida de herramientas de este turno; por ejemplo, valores recordados de chats anteriores, transcripciones pegadas o supuestos del usuario.",
  },
  "home.chain.result": { en: "Result", zh: "结果", fr: "Résultat", es: "Resultado" },
  "home.chain.result_body": {
    en: "The structured output a tool returned in this turn, with its diagnostics.",
    zh: "工具在本轮返回的结构化输出及其诊断信息。",
    fr: "La sortie structurée renvoyée par un outil dans ce tour, avec ses diagnostics.",
    es: "La salida estructurada que devolvió una herramienta en este turno, con sus diagnósticos.",
  },
  "home.chain.result_records": {
    en: "Values, convergence diagnostics and the publication gate with its stated reasons.",
    zh: "计算数值、收敛诊断，以及是否满足发表要求的检查结果和原因。",
    fr: "Valeurs, diagnostics de convergence et le verdict de publication avec ses raisons.",
    es: "Valores, diagnósticos de convergencia y la puerta de publicación con sus motivos.",
  },
  "home.chain.result_refuses": {
    en: "Self-supplied tool results and synthetic Python output — never observational evidence.",
    zh: "自行提供的工具结果，以及用 Python 生成的合成数据。这些都不能当作观测证据。",
    fr: "Résultats d’outil fournis par l’utilisateur et sorties Python synthétiques — jamais des preuves observationnelles.",
    es: "Resultados de herramientas aportados por el usuario y salidas sintéticas de Python: nunca son evidencia observacional.",
  },
  "home.chain.run": { en: "Tool run", zh: "工具运行", fr: "Exécution", es: "Ejecución" },
  "home.chain.run_body": {
    en: "A registered tool executed by the backend, not a transcript of one.",
    zh: "服务器实际运行的已登记工具。只有一段文字记录，不算实际运行。",
    fr: "Un outil enregistré exécuté par le backend, pas sa transcription.",
    es: "Una herramienta registrada ejecutada por el backend, no una transcripción.",
  },
  "home.chain.run_records": {
    en: "Tool name, inputs, job identity and execution status.",
    zh: "工具名称、输入内容、任务编号和运行状态。",
    fr: "Nom de l’outil, entrées, identité du job et statut d’exécution.",
    es: "Nombre de la herramienta, entradas, identidad del trabajo y estado de ejecución.",
  },
  "home.chain.run_refuses": {
    en: "Failed, empty or configuration-only runs as support — they stay visible, labelled, and unclaimable.",
    zh: "失败、没有返回结果或只完成配置的运行，不能作为结论依据。记录仍会保留并注明状态，但不可引用。",
    fr: "Utiliser comme appui des exécutions échouées, vides ou de configuration — elles restent visibles, étiquetées et non citables.",
    es: "Usar como respaldo ejecuciones fallidas, vacías o solo de configuración: siguen visibles, etiquetadas y no citables.",
  },
  "home.chain.dataset": { en: "Dataset", zh: "数据集", fr: "Jeu de données", es: "Conjunto de datos" },
  "home.chain.dataset_body": {
    en: "A registered table or likelihood with a pinned release and checksum.",
    zh: "已登记的数据表或似然，版本和文件校验值都已固定。",
    fr: "Une table ou vraisemblance enregistrée, version figée et somme de contrôle.",
    es: "Una tabla o verosimilitud registrada, con versión fijada y suma de verificación.",
  },
  "home.chain.dataset_records": {
    en: "Release pin, checksum, covariance fidelity and do-not-combine rules.",
    zh: "固定的数据版本、文件校验值、协方差保真度，以及哪些数据不能组合使用。",
    fr: "Version figée, somme de contrôle, fidélité de la covariance et règles d’incompatibilité.",
    es: "Versión fijada, suma de verificación, fidelidad de la covarianza y reglas de no combinación.",
  },
  "home.chain.dataset_refuses": {
    en: "A compressed approximation presented as the full likelihood, or a requested dataset that did not run counted as part of the result.",
    zh: "把压缩近似当作完整似然，或把用户要求使用、却未参与计算的数据集算进结果。",
    fr: "Une approximation compressée présentée comme la vraisemblance complète, ou un jeu demandé mais non exécuté compté dans le résultat.",
    es: "Una aproximación comprimida presentada como la verosimilitud completa, o un conjunto solicitado que no se ejecutó contado como parte del resultado.",
  },
  "home.chain.citation": { en: "Citation", zh: "引用来源", fr: "Citation", es: "Cita" },
  "home.chain.citation_body": {
    en: "The paper or archive the registered data comes from.",
    zh: "已登记数据对应的原始论文或数据档案。",
    fr: "L’article ou l’archive dont proviennent les données enregistrées.",
    es: "El artículo o archivo del que provienen los datos registrados.",
  },
  "home.chain.citation_records": {
    en: "Bibliographic identifiers and source URLs pinned in the registry.",
    zh: "系统登记并固定的文献标识符和来源链接。",
    fr: "Identifiants bibliographiques et URL de source figés dans le registre.",
    es: "Identificadores bibliográficos y URL de origen fijados en el registro.",
  },
  "home.chain.citation_refuses": {
    en: "Invented bibcodes, and digits inside identifiers treated as measurements.",
    zh: "编造的 bibcode，以及把标识符中的数字当作测量值。",
    fr: "Des bibcodes inventés, ou les chiffres d’un identifiant pris pour des mesures.",
    es: "Bibcodes inventados y dígitos de identificadores tomados como mediciones.",
  },

  // Result tiers
  "home.tiers.eyebrow": { en: "Result tiers", zh: "结果分级", fr: "Niveaux de résultat", es: "Niveles de resultado" },
  "home.tiers.title": {
    en: "A finished run is not the same as a citable result.",
    zh: "运行完成，不等于结果可以引用。",
    fr: "Une exécution terminée n’est pas un résultat citable.",
    es: "Una ejecución terminada no es un resultado citable.",
  },
  "home.tiers.lead": {
    en: "Cosmology fits carry one of three tiers from the publication gate. Every tier stays visible with its reasons; only publication-tier results can support a claim.",
    zh: "系统按发表要求，将宇宙学拟合结果分为三档，并说明原因。只有“可发表”档的结果才能作为科学结论的依据。",
    fr: "Les ajustements cosmologiques reçoivent l’un des trois niveaux de la porte de publication. Chaque niveau reste visible avec ses raisons ; seul le niveau publication peut appuyer une affirmation.",
    es: "Los ajustes cosmológicos reciben uno de tres niveles de la puerta de publicación. Cada nivel sigue visible con sus motivos; solo el nivel de publicación puede respaldar una afirmación.",
  },
  "home.tiers.claimable": { en: "Can support a claim", zh: "能否作为结论依据", fr: "Peut appuyer une affirmation", es: "Puede respaldar una afirmación" },
  "home.tiers.yes": { en: "Yes", zh: "可以", fr: "Oui", es: "Sí" },
  "home.tiers.no": { en: "No", zh: "不可以", fr: "Non", es: "No" },
  "home.tiers.when": { en: "When", zh: "何时出现", fr: "Quand", es: "Cuándo" },
  "home.tiers.shown": { en: "How it is shown", zh: "如何呈现", fr: "Présentation", es: "Cómo se muestra" },
  "home.tiers.publication": { en: "Publication", zh: "可发表", fr: "Publication", es: "Publicación" },
  "home.tiers.publication_when": {
    en: "The run passed the publication gate: claimable inputs, a full-fidelity likelihood and convergence diagnostics that meet the publication requirements.",
    zh: "已通过发表要求检查：输入可作为结论依据、使用完整保真似然，且收敛诊断达到发表标准。",
    fr: "L’exécution a franchi la porte de publication : entrées citables, vraisemblance complète et diagnostics de convergence conformes aux exigences de publication.",
    es: "La ejecución superó la puerta de publicación: entradas citables, verosimilitud completa y diagnósticos de convergencia que cumplen los requisitos de publicación.",
  },
  "home.tiers.publication_shown": {
    en: "Marked publication-ready, with its diagnostics alongside.",
    zh: "标注为可发表，并附带诊断信息。",
    fr: "Marqué prêt pour publication, diagnostics à l’appui.",
    es: "Marcado como listo para publicación, con sus diagnósticos.",
  },
  "home.tiers.exploratory": { en: "Exploratory", zh: "探索性", fr: "Exploratoire", es: "Exploratorio" },
  "home.tiers.exploratory_when": {
    en: "The run produced a result, but at least one publication requirement is not met — for example, convergence diagnostics short of the publication bar. The result lists the reasons.",
    zh: "运行得出了结果，但至少有一项发表要求未满足，例如收敛诊断未达到发表标准。结果中会列出具体原因。",
    fr: "L’exécution a produit un résultat, mais au moins une exigence de publication n’est pas remplie — par exemple des diagnostics de convergence en deçà du seuil. Le résultat en indique les raisons.",
    es: "La ejecución produjo un resultado, pero al menos un requisito de publicación no se cumple; por ejemplo, diagnósticos de convergencia por debajo del umbral. El resultado indica los motivos.",
  },
  "home.tiers.exploratory_shown": {
    en: "Shown with an exploratory warning that names the shortfall.",
    zh: "标注为探索性结果，并说明哪些要求尚未满足。",
    fr: "Affiché avec un avertissement exploratoire qui précise l’écart.",
    es: "Se muestra con una advertencia exploratoria que indica la carencia.",
  },
  "home.tiers.blocked": { en: "Blocked", zh: "未通过检查", fr: "Bloqué", es: "Bloqueado" },
  "home.tiers.blocked_when": {
    en: "The publication gate refused the result — for example, because a likelihood-fidelity check failed. It stays on screen for diagnosis.",
    zh: "结果未通过发表要求检查，例如似然保真检查失败。结果仍会显示，仅供排查问题。",
    fr: "La porte de publication a refusé le résultat — par exemple parce qu’un contrôle de fidélité de la vraisemblance a échoué. Il reste affiché pour diagnostic.",
    es: "La puerta de publicación rechazó el resultado; por ejemplo, porque falló una comprobación de fidelidad de la verosimilitud. Se mantiene en pantalla para diagnóstico.",
  },
  "home.tiers.blocked_shown": {
    en: "Kept on screen for diagnosis and labelled “do not cite”.",
    zh: "保留结果供排查问题，并标注“请勿引用”。",
    fr: "Conservé à l’écran pour diagnostic, étiqueté « ne pas citer ».",
    es: "Se mantiene en pantalla para diagnóstico, con la etiqueta «no citar».",
  },

};
