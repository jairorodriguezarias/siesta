# Auditoría de cierre del objetivo — 18 de diciembre de 2026

La auditoría comenzó en `a2867a3` y contrastó cada criterio con código,
regresiones y evaluaciones. Los incrementos siguientes conservan el historial
de hallazgos y sus correcciones; sus pendientes describen aquel momento.
La tabla y el cierre final recogen el estado actual de las 17 issues.

## Cobertura de aceptación actual

| Issue | Evidencia localizada | Resultado de esta auditoría |
|---|---|---|
| I01 | `agents.py`, `pi.py`, `test_agents.py`, `test_native_isolation.py` | Cotejo de aceptación completo: definición cargada por llamada, permisos Python, errores explícitos y aislamiento nativo. |
| I02 | `model_selection.py`, `model_revisions.py`, CLI, tests de selección y transacciones | Precedencia, rutas por fase/agente, snapshot por llamada, persistencia e independencia entre proyectos cotejados. Cotejo completo respaldado por la suite de 546 tests de este incremento. |
| I03 | `reviews.py`, `review_evidence.py`, `review_disputes.py`, pruebas de política/evidencia | Cotejo completo: contratos estrictos, límites normal/profundo, reintento/contexto compartidos, contraevidencia independiente y comprobaciones tras reparar. |
| I04 | Revisión final en `phases.py`, pruebas de recuperación/binding/checkpoint | Cotejo completo: contexto independiente, doble aprobación antes del proxy, reparaciones verificadas y aprobación vinculada a contenido, configuración y evidencia original. |
| I05 | `issue_reviews.py`, pruebas de recuperación/binding/disputas/tiempo | Cotejo completo: tests→revisión→registro, conservación de requisitos previos, rechazo con recuperación, reanudación sin duplicación y elección explícita validada por diseño. |
| I06 | `intent_review.py`, tests de intención, política, entrevista e integración | Cotejo completo: revisión nueva tras corregir, política profunda, presupuestos y migración conservadora. Suite integral actual de 574 tests aprobada; ver criterios y límites más abajo. |
| I07 | `design.py`, `design_session.py`, `test_design.py` | Cotejo completo: cobertura/estrategias/dependencias, reparaciones dentro de intención, validación y journal/commit antes de nueva revisión e inmutabilidad de contratos para workers. |
| I08 | `skill_versions.py`, `learn.py`, `test_skill_versions.py`, `test_skill_context.py`, `test_learn.py` | Cotejo completo: propuestas separadas, contenido anterior/candidato y evidencia; snapshots por proyecto usados realmente por Pi y conservados al reanudar; namespace limitado a fábrica. |
| I09 | `skill_scenarios.py`, `scenario_assertions.py`, `pi_events.py`, `evaluate.py` y tests independientes | Cotejo completo del lector/ejecutor: esquema estricto, etapas separadas, registros nativos, aislamiento y rutas reales. Ver límites de aserciones y evaluación más abajo. |
| I10 | Escenarios y `TEST.md` de `human-proxy`, tests de protocolo/contexto | Cotejo completo: decisiones, ambigüedad, ejemplos y contexto; cuatro respuestas reales pasan al reevaluarlas con las comprobaciones corregidas. |
| I11 | Escenarios y `TEST.md` de `issue-executor`, recuperación y pytest real | Cotejo completo del paquete: cinco escenarios sin frases obligatorias, 28 regresiones y gates de Git/pytest. Incumplimientos reales del modelo quedan registrados, no aprobados. |
| I12 | Escenarios, `TEST.md`, `test_learner_contract.py` y registrador | Cotejo completo: 38 tests focales y 7/7 escenarios reales; propuestas/evidencia, abstención, ejemplos y reglas protegidas comprobados. |
| I13 | `skill_reviews.py`, `skill_activation.py`, tests de política y activación | Cotejo completo: política común, escenarios con evidencia, activación atómica y conservación de límites/versiones. Suite integral actual de 605 tests aprobada; ver criterios y límites del incremento. |
| I14 | `model_catalog.py`, `ollama_profile.py`, tests de catálogo, evidencia y HTTP | Cotejo completo: identidad, ámbito de validación y endpoint efectivo. Suite integral de 638 tests, navegador y consulta nativa aprobados; inferencia real separada en I17. |
| I15 | `model_picker.mjs`, adaptador web, `model_revisions.py` | Cotejo completo: rutas, herencia, reanudación, transacciones y bloqueo de controles. Suite integral de 638 tests y navegador aprobados, incluido estado de validación y cloud directo. |
| I16 | `reviews.py`, `events.py`, frontal | Cotejo completo: identidad/ronda/hallazgos en UI, selección de política, presupuesto persistido de todos los consumidores, espera excluida y métricas desconocidas. Corregidos hallazgos minor/info ocultos y tiempo interrumpido del diseño. |
| I17 | `migration.py`, pruebas con Git real, evaluaciones y documentación | Cotejo completo: revalidación activa y evidencia fijada, historial conservado, terminados idempotentes. Cloud verificado con 25 llamadas y reanudación intacta; local/mixto no ejecutados por falta de perfiles compatibles. |

Cada cierre se apoya en criterios, código y evidencia correspondientes. Los
resultados de modelos se conservan por separado: completar la implementación
no convierte en aprobados los escenarios que el modelo incumplió.

## Incremento: reanudación del crítico de intención

- Guarda cada intento antes de la llamada y su respuesta o fallo al terminar.
- Consume un intento cuando una llamada queda interrumpida.
- Conserva el límite al reanudar entradas idénticas y reutiliza el informe válido.
- Vincula el informe a entradas, definición, instrucciones y ruta efectiva.
- Archiva la evidencia anterior cuando cambian las entradas/configuración o
  cuando un registro antiguo carece de fingerprint.
- Mantiene las decisiones sin resolver bloqueadas sin repetir el blocker del
  crítico en cada reanudación.
- Rechaza evidencia ilegible sin llamar al modelo ni sobrescribirla.

Pruebas específicas: trece casos en `test_intent_review.py`, incluido agotamiento
tras dos interrupciones, y la integración
`test_intent_critic_blocks_specification_for_a_new_user_decision` con dos
ejecuciones CLI sobre el mismo proyecto. Antes del cambio, tres reanudaciones
consumían seis llamadas y una interrupción no dejaba registro del intento.

La integración de política profunda, presupuesto y formato común sigue
pendiente. Este incremento no convierte I06 ni el objetivo completo en Done.

Validación del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 508 tests,
  151.531 segundos, exit 0.
- Después de añadir dos comprobaciones adicionales de invalidación de caché,
  `python3 -B -m unittest discover -s tests -p test_intent_review.py -q`:
  los 13 casos de intención aprobados. El código de producción no cambió
  durante la ejecución de la suite general.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- `git diff --check`: aprobado.
- No se ejecutaron modelos reales en este incremento.

## Incremento: revisión de diseño bajo la política común

- Sustituye los contadores privados del diseño por `ReviewSession`, con informes
  estrictos y hallazgos que incluyen gravedad, ubicación, evidencia y corrección.
- Aplica la política normal o profunda guardada en el proyecto; una reparación
  en modo profundo exige dos rondas limpias sobre los mismos documentos.
- Integra los fallos mecánicos de cobertura y dependencias en el veredicto,
  incluso cuando los tres modelos responden con aprobación.
- Conserva rondas, intentos, reparaciones y presupuesto al reanudar, también
  después de interrumpir una llamada al planificador.
- Guarda la propuesta validada antes de editar documentos; recupera las
  comprobaciones posteriores a un commit sin duplicar el commit ni la llamada.
- Vincula la aprobación a documentos, definiciones, instrucciones, política y
  rutas de modelos; rechaza mutaciones durante la revisión.
- Migra los intentos antiguos sin conceder reintentos adicionales; una
  interrupción durante la propia migración no elimina el consumo previo.
- Rechaza rutas de evidencia mediante enlaces simbólicos antes de llamar a Pi.

Las pruebas nuevas reprodujeron cuatro defectos antes de corregirlos:
reanudación de hallazgos tras interrumpir al planificador, repetición de checks
ya completados después del commit, caché válida tras cambiar instrucciones y
falta de protección del archivo de salida del revisor.

Validación del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 527 tests,
  153.201 segundos, exit 0.
- La primera ejecución integral detectó una incompatibilidad del informe
  Markdown: faltaba la marca `FAIL` esperada por la integración. Se restituyó
  esa marca y el motivo de bloqueo; la suite completa se repitió tras corregirla.
- Los 32 casos de diseño incluyen reparación con Git real, migración y fallos
  por interrupción; los tests comunes de revisión y presupuesto también pasan.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- `bash -n factory/bin/siesta.sh` y `git diff --check`: aprobados.

Limitaciones: no se ejecutaron modelos reales en este incremento. Un registro
antiguo sin métricas conserva el tiempo histórico como desconocido. Las ediciones
sin commit necesitan reconciliación antes de continuar; el mecanismo conserva
el trabajo que no pueda atribuir con seguridad a su propuesta validada.
I06, I13, I15, I16 e I17 mantienen trabajo pendiente; este incremento no cierra el
objetivo completo.

## Cotejos adicionales de aceptación

I01: `build_args()` resuelve y valida el registro, carga Markdown y añade
identidad y definición al prompt en cada invocación. `permitted_tools()`
restringe las herramientas a la allowlist Python; una declaración Markdown no
la amplía. Las definiciones ausentes o inválidas fallan antes de iniciar Pi.
Los argumentos de aislamiento deshabilitan descubrimiento, sesiones y prompts
implícitos. Las aserciones de `test_agents.py` y las pruebas nativas de
`test_native_isolation.py` cubren estos cuatro criterios; no se depende de la
obediencia del modelo para habilitar o deshabilitar herramientas.

I15, hallazgo reproducido en un proyecto temporal: después de guardar una
selección válida, escribir un historial inválido en
`.siesta/model-selection-revisions.json` y solicitar otra selección hace que
`save_project()` lance `ValueError`, pero `load_project()` ya devuelve la nueva
selección. En el CLI, `_invalidate_model_approvals()` se ejecuta después de
`save_project()`, por lo que ese fallo evita la invalidación. Debe validarse y
registrarse la transición antes de publicar la configuración, y recuperarse
sin perder la revisión ni las invalidaciones tras una interrupción. Este fallo
se corrige en el incremento descrito a continuación.

## Incremento: publicación recuperable de modelos

- `model_revisions.py` valida el historial antes de cualquier cambio y guarda
  una transición pendiente con la selección anterior, candidata y revisión.
- La revisión se publica antes de invalidar diseño, revisión final y
  verificación; la selección candidata solo se publica después de invalidarlas.
- Una interrupción en cualquiera de esas escrituras conserva trabajo
  recuperable. Reintentar no duplica la revisión ni sobrescribe conflictos.
- La CLI y el frontal recuperan la elección pendiente para reanudar. Las
  llamadas Pi ya construidas mantienen la ruta capturada al iniciarse.
- La identidad de un producto completado se conserva al revalidarlo, incluso
  después de interrumpir el cambio de modelos o fallar la verificación.
- Se elimina la invalidación separada del CLI: el guardado de la selección
  contiene la transición completa, evitando el intervalo entre ambas acciones.

Un agente independiente escribió las pruebas de persistencia antes del cambio:
12 casos, 9 fallos reproducidos y 3 protecciones existentes correctas. La
revisión independiente posterior encontró un registro pendiente JSON `null`
que se trataba como ausente; su regresión también se corrigió. Las pruebas de transacciones pasan. Dos pruebas adicionales reprodujeron la pérdida de la
elección pendiente en la CLI; ahora pasan junto con reanudación mediante Pi
simulado y Git real, restauración del selector del frontal y aislamiento de
configuraciones entre proyectos.

La revisión de los puntos de entrada añadió una reproducción con Git real:
repetir una iteración ya terminada tras cambiar modelos creaba otro commit de
finalización. El CLI distingue ahora esa reanudación de una petición nueva y
mantiene la identidad de revalidación hasta completar la verificación. La
regresión y la suite de iteraciones pasan (31 tests en conjunto).

Cotejo I02: `resolve_route()` implementa agente/fase → fase → snapshot del rol.
`PHASES` distingue entrevista, especificación y planificación; `run_pi()` lee
la selección del proyecto y construye una lista de argumentos y métricas para
esa llamada. `normalize_selection()` crea diccionarios separados; guardar otra
selección no altera argumentos ya construidos, otro proyecto ni los defaults.
Los tests inspeccionan los argumentos efectivos de Pi, las rutas heredadas y
la configuración conservada al reanudar.

Validación integral del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 546 tests,
  158.779 segundos, exit 0, después de corregir la repetición de iteraciones.
- La ejecución anterior de 545 tests también pasó; la revisión independiente
  añadió después el caso de iteración repetida y se volvió a ejecutar la suite.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- `bash -n factory/bin/siesta.sh`, revisión independiente y `git diff --check`:
  aprobados. No se ejecutaron modelos reales para este cambio de persistencia.

Límite de I15 aún abierto: `agentRow()` muestra la ruta heredada a partir del
rol de la fase, aunque el rol del agente puede diferir; además la etiqueta no
se recalcula al cambiar la fase o el agente. La selección efectiva en Python
usa el rol correcto, pero el frontal puede mostrar una herencia equivocada.
Este cotejo proviene de leer el resolvedor, el constructor del selector y las
aserciones de navegador: las pruebas existentes verifican los valores enviados,
pero no esa etiqueta dinámica. No se da I15 por terminada.

## Cotejo I08: versiones de skills y propuestas

`propose_skill_updates()` guarda nodos `skill_proposal` con contenido anterior
obtenido del snapshot, contenido candidato completo, motivo, evidencia y estado
pendiente; las observaciones usan otro tipo de nodo. No escribe archivos activos.
El nombre, ámbito y acción correspondiente se validan antes de registrar una
propuesta, y los nombres de skills adaptadas se rechazan para aprendizaje.

`pin_project()` copia el árbol de skills de fábrica y adaptadas, registra hashes
de cada archivo y verifica esos mismos snapshots al reanudar. `resolve_paths()`
es invocado por `run_pi()` antes de construir los argumentos o incluir el texto
de skills; una skill añadida después de fijar versiones no se incorpora al run.
`test_run_pi_uses_project_pinned_skill_after_active_file_changes` inspecciona la
entrada real del proceso Pi simulado y comprueba que contiene la versión fijada,
no la versión activa modificada. Los tests de propuestas comprueban el contenido
anterior, el motivo, las fuentes y la ausencia de activación. Los de snapshots
cubren reanudación, cambios de contenido, nuevas skills y rutas mediante symlinks.
I13 conserva su auditoría pendiente: aprobar I08 no aprueba la activación automática.

## Incremento: herencia visible de modelos por agente

El catálogo expone `agent_roles` desde el registro Python. Las filas avanzadas
usan la selección explícita de fase y, en su ausencia, el rol del agente;
recalculan la etiqueta al cambiar cualquiera de esas selecciones. Actualizar
la etiqueta conserva los modelos explícitos elegidos.

La prueba de navegador reprodujo primero una etiqueta cloud cuando la fase
seleccionada usaba un modelo local. Ahora comprueba esa transición, el cambio
de agente con roles distintos, la eliminación de una excepción de fase y la
restauración de rutas guardadas al reanudar. También comprueba modelos pendientes
de preparación y un error de lanzamiento seguido de reintento sin perder las
selecciones. La prueba de catálogo contrasta los roles publicados con sus agentes.

Validación del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 547 tests,
  160.131 segundos, exit 0.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador;
  incluye entrevista, recarga, gestión de proyectos, parada, rutas y vista móvil.
- Captura del selector inspeccionada en `.runtime/desktop-check/model-picker.png`.
- `bash -n factory/bin/siesta.sh` y `git diff --check`: aprobados.

No se ejecutaron modelos reales en este incremento. Las comprobaciones de
navegador capturan peticiones y respuestas controladas de la API.

## Incremento: intención bajo la política común

- La revisión de intención usa `ReviewSession`; conserva rondas, reintentos,
  reparaciones, llamadas y tiempo activo al reanudar.
- Una corrección respaldada por citas se aplica en Python, repite la validación
  de la propuesta y recibe otra revisión aislada. La política profunda exige
  dos rondas limpias consecutivas de la misma versión.
- La propuesta y su aplicación usan la llamada del crítico ya contabilizada;
  no se suma una llamada ficticia. La reparación sí consume uno de los dos
  cambios permitidos por la política.
- La sesión común conserva respuestas originales e informes estructurados con
  gravedad, ubicación, evidencia y corrección. El resumen de entrevista apunta
  a esa sesión; una sesión ausente o informes incompletos impiden aprobar.
- Los registros antiguos se archivan y migran sin renovar intentos. Las
  aprobaciones antiguas necesitan revisión actual; las correcciones y decisiones
  pendientes se conservan. Una interrupción al publicar el resumen no duplica
  el consumo importado.
- La medición del tiempo cubre la llamada interrumpida, pero excluye la espera
  hasta reanudar. Sin métricas antiguas, ese tiempo permanece desconocido.

El agente independiente escribió 18 casos que fallaban antes de implementar.
Su revisión posterior añadió tres regresiones: dos reprodujeron la pérdida
de límites al borrar la sesión y la aceptación de un informe incompleto; la
tercera verificó la recuperación de una migración interrumpida. Los dos defectos
se corrigieron y la revisión posterior no encontró bloqueos concretos.

Cotejo de I06:

- `phase0()` invoca el crítico después de entrevista, modo automático o cierre
  autónomo. `InterviewDialog` conserva la confirmación y comprueba la corrección
  de una interfaz contradictoria con la respuesta humana.
- El prompt compara requisitos omitidos, contradicciones y alcance sin respaldo
  con la petición original y respuestas explícitas. Los tests de intención
  cubren omisión de uso offline, retirada de sincronización no solicitada y
  rechazo de citas extraídas de borradores rechazados o unidas entre respuestas.
- Python valida las citas, aplica la propuesta y exige nueva revisión. Los tests
  de política ejercitan dos reparaciones, reincidencia, límite agotado y dos
  rondas limpias; los de recuperación interrumpen llamadas y revalidaciones.
- Un nuevo dato que deba decidir el usuario queda como blocker, sin `spec.md`
  ni nuevas llamadas al reanudar idénticas entradas. La integración CLI lo
  comprueba con Pi simulado y Git real.
- La integración de cierre autónomo corrige la intención, realiza dos rondas
  limpias, comprueba el texto registrado en KB y enviado a especificación, y
  reanuda un proyecto terminado sin otra revisión de intención.

Validación integral del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 574 tests,
  161.586 segundos, exit 0.
- La primera ejecución integral detectó una prueba de entrevista cuyo Pi
  simulado repetía la corrección sin aprobar la candidata revisada. Se actualizó
  para verificar ambas llamadas y se repitió la suite completa.
- Los 39 tests de intención y política, las 48 pruebas de fases y la integración
  CLI específica también pasaron por separado.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- Revisión independiente, `bash -n factory/bin/siesta.sh` y `git diff --check`:
  aprobados.

No se han ejecutado modelos reales en este incremento: la detección semántica
sigue siendo juicio del modelo; estas pruebas verifican los contratos y las
decisiones de Python. I13, I16 e I17 y los cotejos restantes siguen pendientes.

## Incremento: revisión y activación de skills bajo la política común

`skill_reviews.py` sustituye el bucle local de reintentos por una sesión común
por propuesta. Usa la política del proyecto, exige dos rondas limpias en modo
profundo y conserva intentos, llamadas y tiempo activo al reanudar. Las llamadas
nativas de escenarios comparten ese presupuesto, reciben las rutas del proyecto
y guardan modelo, agente, respuestas y registros de ejecución; tokens y coste
permanecen desconocidos. Un callback de evaluación inyectado en las pruebas
consume una llamada externa, sin atribuirle un modelo real.

El revisor independiente recibe versiones anterior/candidata, motivo, fuentes
y resultados completos. La conversación y el veredicto del aprendiz quedan
fuera del prompt, y la invocación deshabilita descubrimiento implícito de
instrucciones. Las ejecuciones de escenarios registran explícitamente la skill
candidata para evaluar su comportamiento. Los resultados terminados se
conservan al interrumpirse una suite; no se repiten al reanudar el escenario
pendiente ni tras fallar el revisor.

Cotejo de I13:

- La revisión compara textos completos y evidencia; `test_skill_review_policy`
  inspecciona aislamiento, contexto y cambios de modelo/definición.
- Antes de aprobar, Python exige los IDs de la suite y vuelve a calcular las
  aserciones usando respuestas reales y registros de ejecución. Los tests
  rechazan etiquetas `passed` vacías, afirmaciones de herramientas sin registros
  y respuestas vacías que antes aprobaban comprobaciones negativas.
- Una evaluación inválida, ausente o insuficiente conserva la propuesta
  pendiente. Un hallazgo concreto la rechaza; ambos resultados mantienen
  intacto el veredicto del producto.
- La aprobación depende del árbol de la skill y de las rutas e instrucciones
  revisadas. Cambiar la candidata o sus tests durante evaluación impide activar.
  Cambiar la versión activa o la configuración durante revisión también impide
  el reemplazo.
- `skill_activation.py` conserva bloqueo de escritura, reemplazo atómico,
  respaldo y diario. Los tests comprueban recuperación de una interrupción y
  conservación de una edición externa, además del snapshot previo del proyecto.
  Las futuras fijaciones de versiones leen los archivos activos actualizados.

El agente independiente añadió 20 casos, con 19 fallos reproducidos en la base.
Su revisión posterior encontró otros tres fallos con regresiones: debilitación
de la propia suite candidata, sobrescritura de una edición externa al recuperar
y pérdida de duración histórica. Se corrigieron los tres. La migración conserva
los intentos anteriores y las métricas disponibles; el tiempo de escenarios
antiguos sin métricas sigue declarado desconocido.

Validación integral del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 605 tests,
  161.552 segundos, exit 0.
- `python3 -B -m unittest discover -s tests -p 'test_skill*.py' -v`: 74 tests,
  incluidos los 23 casos independientes de política, migración y recuperación.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- Revisión independiente, `bash -n factory/bin/siesta.sh` y `git diff --check`:
  aprobados.

En este incremento no se han invocado modelos reales: el camino de escenarios
usa un invocador controlado y construye los argumentos reales de Pi para
comprobar la selección efectiva.
El adaptador de texto de Pi no aporta registros estructurados de herramientas;
cuando faltan, una afirmación de ejecución no permite activar la propuesta.

## Incremento: evidencia de compatibilidad y catálogo del perfil efectivo

La auditoría de I14 reprodujo validaciones obsoletas después de reemplazar un
modelo, aprobación del perfil nuevo si cambiaba durante la comprobación,
pruebas de texto presentadas como pruebas de herramientas y aceptación de
`NOT SIESTA_MODEL_READY` por coincidencia parcial. Los registros malformados
podían fallar con excepciones o aprobar con valores no booleanos.

La primera reproducción independiente cubrió diez casos, ocho con defectos.
La revisión añadió casos sobre campos ausentes, digest desconocido, credenciales,
endpoints por modelo y perfil no configurado. Las 27 regresiones independientes
pasan. La revisión posterior no encontró bloqueos concretos en el cambio.

Cotejo de I14:

- El catálogo conserva IDs exactos de Pi, configuración y Ollama. Publica
  `origin`, `advertised`, `installed`, `available`, `pi_registered`, `validation`
  y `preparation`. Los tests distinguen cloud directo, tags cloud instalados en
  un daemon, modelos locales y modelos sin registrar.
- `ollama_profile.py` resuelve el endpoint del perfil y las excepciones por
  modelo. El inventario del servidor principal no acredita el modelo de otro
  endpoint. Perfiles inválidos o desconocidos quedan pendientes, sin consultar
  un daemon alternativo. Pi lista con extensiones deshabilitadas, como las
  llamadas aisladas de comprobación.
- Las credenciales de servidor se usan solo en el endpoint configurado; la API
  no las devuelve. Los tests cubren claves guardadas literales, variables de
  entorno, encabezados y sus precedencias. Dos servidores HTTP temporales
  comprueban que una redirección no reenvía la credencial ni acredita otro
  inventario. El GET no ejecuta comandos de credenciales.
- El POST autenticado de compatibilidad mantiene el ID exacto y prueba texto y,
  si se solicita, escritura nativa en un directorio temporal eliminado después.
  La respuesta de texto debe ser exacta; narración, archivo symlink y una
  llamada fallida que dejó un archivo no permiten aprobar.
- La evidencia distingue texto, escritura, fallo, ausencia, invalidez y
  obsolescencia. Queda vinculada al perfil, credenciales resueltas y digest de
  instalación. Cambios durante la prueba, registros incompletos y revisiones
  desconocidas impiden certificar. Las validaciones antiguas necesitan repetirse.
- No hay sustitución de modelo. Se mantienen los casos de Ollama no disponible,
  autenticación fallida y falta de registro, más pruebas HTTP de origen y token.

Cotejo de I15:

- `renderPicker()` cubre las fases y las excepciones por agente; el rol publicado
  por Python determina la etiqueta heredada. El navegador comprueba Local/Cloud,
  dos fases distintas, una excepción por agente y el recálculo de herencia.
- `readPicker()` envía rutas a `/api/run`; `Desktop.start()` valida y escribe el
  archivo pasado mediante `--model-selection`. La integración CLI con Git real y
  Pi simulado captura `--model planning-agent-model`, su precedencia y el snapshot.
  Los tests de `run_pi()` verifican la selección del proyecto usada por llamada.
- La reanudación recupera rutas guardadas; `model_revisions.py` registra e
  invalida antes de publicar cambios, con recuperación sin duplicar revisiones
  ni commits. Los tests de transacciones y navegador ejercitan esos caminos.
- Los fieldsets y el lanzamiento quedan bloqueados durante la ejecución; el
  backend conserva su exclusión mutua. Los errores de preparación no descartan
  las selecciones. El navegador mantiene entrevista, recarga, Snake y móvil.
- Las opciones muestran el estado de comprobación y dejan disponibles los
  modelos de cloud directo que el catálogo confirma disponibles. La falta de
  identidad de instalación se muestra como preparación pendiente.

Validación del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 638 tests,
  161.831 segundos, exit 0.
- Los 69 tests de modelos, incluidos 27 casos independientes, y los seis tests
  de perfil/HTTP pasaron también por separado.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador. La
  captura del selector se inspeccionó visualmente.
- Revisión independiente, `bash -n factory/bin/siesta.sh` y `git diff --check`:
  aprobados.

Consulta nativa sin inferencia: Pi y el Ollama configurado responden; el catálogo
contiene once IDs, uno instalado/disponible y registrado (`glm-5.3-flash:cloud`).
Los demás se muestran pendientes de registro, incluidos los defaults antiguos.
Ningún modelo queda marcado como validado por esa consulta. No se han ejecutado
pruebas reales de comportamiento del modelo en este incremento.
Una prueba adicional con Pi nativo, perfil temporal y comando de credenciales
que habría creado un archivo centinela verificó que `--offline --no-extensions
--list-models ollama` lista el ID sin ejecutar ese comando.

Límites: esta comprobación prueba texto y escritura, no compatibilidad completa
de shell ni la capacidad de terminar un producto. Los perfiles con comandos de
credenciales o autenticación no resoluble por el catálogo quedan explícitamente
pendientes; no se ejecutan comandos al leer el catálogo. Las evaluaciones reales
de proyectos local, cloud y mixto siguen dentro de I17.

## Incremento: evidencia y contenido de las aprobaciones de código

La auditoría de I03–I05 reprodujo aprobaciones sin respuesta original, sin todos
los especialistas o sin decisión positiva del proxy. También detectó cambios
de código o configuración durante llamadas que conservaban la aprobación,
sesiones borradas que reiniciaban límites y una huella del proxy calculada con
la skill activa en lugar del snapshot usado por el proyecto.

`review_evidence.py` valida respuestas originales contra informes, rondas limpias
de la misma versión, decisiones externas, comprobaciones de reparaciones y
consumo registrado. El índice común conserva los IDs creados y bloquea si falta
una sesión. La revisión final también bloquea si desaparece su registro activo.
La migración usa esta validación común; conserva el carácter histórico de las
issues completadas, sin exigir que el producto siga idéntico después de otras issues.

`review_inputs.py` unifica las instrucciones, permisos, rutas de revisión y
reparación, política y skills fijadas. La revisión final incluye intención y
decisiones del proxy; la huella de Git incorpora modos ejecutables y destinos
de enlaces. Ambos puntos de entrada comprueban cambios después de cada llamada;
un cambio externo se conserva y bloquea la aprobación. Cambiar una skill activa
no cambia las instrucciones fijadas de un proyecto ya iniciado.

El agente independiente escribió 28 casos de vinculación, incluidos los dos
defectos que encontró al revisar la primera corrección: migración con evidencia
dañada y renovación de presupuesto al borrar el registro final. Los 28 pasan.
Diez tests adicionales comprueban evidencia, presupuestos y estructuras inválidas;
los cinco de migración usan snapshots e informes reales del motor. La revisión
independiente posterior aprobó esos 43 casos y no encontró otro bloqueo concreto
en este incremento. Los 70 tests de revisión también pasan en conjunto.

La primera suite integral ejecutó 676 tests en 166.195 segundos y encontró dos
expectativas antiguas de caché: retroceder manualmente un checkpoint o borrar
su estado reutilizaba una aprobación anterior al registro de finalización.
Ese registro es una decisión incluida en el contexto del proxy y ahora exige
nueva revisión si se vuelve a abrir el gate. Se actualizaron ambos tests para
exigir las dos revisiones, conservar la verificación y comprobar que ninguna
issue se reimplementa. Los dos casos pasan por separado; no hizo falta otro
cambio de producción.

Validación final del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 676 tests,
  167.027 segundos, exit 0, con ambas expectativas de caché actualizadas.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado; incluye entrevista, rutas,
  reanudación, gestión de proyectos, parada, Snake y móvil, sin errores de navegador.
- Revisión independiente, `bash -n factory/bin/siesta.sh` y `git diff --check`:
  aprobados. No se invocaron modelos reales en este incremento.

I03–I05 quedan explícitamente `In progress`. Sigue pendiente conectar la
contraevidencia del autor con adjudicaciones reales, invalidar el checkpoint
CLI por cambios en definiciones e igualar la recuperación del tiempo activo de
llamadas interrumpidas. Estas limitaciones también constan en la política de
revisión. Este incremento no cierra el objetivo completo ni sustituye las
evaluaciones reales de I17.

## Incremento: contraevidencia y adjudicación en las revisiones de código

`review_disputes.py` conecta el protocolo del autor con un `review-adjudicator`
registrado, con definición propia, sin herramientas y con contexto aislado.
El trabajador puede responder con `REVIEW_COUNTEREVIDENCE:` y un objeto estricto
que identifica el hallazgo y su evidencia. No puede mezclarlo con ediciones ni
disputar de nuevo un hallazgo confirmado. Los ejemplos en bloques de código no
activan el protocolo.

La adjudicación usa el informe estructurado común. Una desestimación no aprueba
el producto: exige una ronda limpia nueva, o dos consecutivas en modo profundo,
y conserva el proxy final. Los hallazgos confirmados o no disputados siguen
requiriendo reparación y tests. Las reparaciones reciben solo los hallazgos
pendientes y la evidencia independiente pertinente.

Los intentos del autor y del adjudicador consumen el presupuesto existente.
Las disputas sin cambios no incrementan el número de reparaciones. La ausencia
de contexto permite una sola ampliación, compartida con el reintento por fallo.
Una interrupción conserva consumo y respuestas; se excluye la espera hasta
reanudar. Las pruebas con reloj controlado verifican 17 + 11 segundos de
adjudicación, sin contar dos horas de espera, y nueve segundos de una respuesta
del trabajador interrumpida. Una adjudicación ya terminada no se repite.

Al agotar las dos reparaciones, Python desactiva las herramientas del trabajador
para que solo pueda aportar contraevidencia. Cuando no caben las rondas limpias
restantes, detiene el flujo antes de otra solicitud. La suite integral inicial
de 717 tests detectó esa llamada extra en modo normal; el guard se corrigió y
la prueba existente pasó sin relajar su expectativa de dos reparaciones.

La revisión independiente escribió 36 casos de entrada pública. Su primera
versión de 22 casos reprodujo 17 fallos y tres errores, con dos protecciones
previas correctas. Después encontró pérdida de respuestas/historial que
permitía reutilizar una aprobación y narraciones del trabajador en el contexto.
Se corrigieron los casos: la adjudicación final recibe intención y decisiones
sin el texto de completados, y las revisiones de issues reciben requisitos
anteriores desde `HEAD:issues.md`, seleccionados por el registro de completados.
Conservan las decisiones pertinentes y excluyen issues futuras y narraciones.
Los 36 casos pasan; la última revisión independiente no encontró otro bloqueo
concreto en este incremento.

Seis tests comprueban el protocolo y los argumentos aislados del agente. Una
integración por CLI utiliza Pi controlado, Git y pytest reales: comprueba el
argumento `--model adjudicator-model`, que la adjudicación precede al registro
de finalización, la nueva ronda limpia y una reanudación sin llamadas ni commits
duplicados. En conjunto, los 43 tests específicos pasan.

Validación final del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 719 tests,
  176.457 segundos, exit 0. La primera pasada de 717 tests tuvo un fallo en
  177.222 segundos; se corrigió el guard de rondas y se añadieron los dos casos
  independientes de permisos tras agotar reparaciones antes de repetir la suite.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- Revisión independiente, `bash -n factory/bin/siesta.sh` y `git diff --check`:
  aprobados. Las llamadas de modelo fueron controladas; no hubo inferencia real.

El cotejo final de I03–I05 continúa abierto: faltan el checkpoint de configuración
y la recuperación temporal de especialistas/proxy, además del cotejo restante
de consumidores. Esta validación no sustituye la evaluación con modelos reales
de I17.

## Incremento: checkpoints y tiempo de revisiones interrumpidas

La CLI valida la sesión original antes de reutilizar una revisión activa. El
checkpoint guarda contenido y configuración; la sesión debe conservar los dos
especialistas obligatorios y el proxy, cuyos marcadores se vuelven a interpretar
con el mismo parser usado en la llamada original. Un rechazo, una petición de
revisión o un ejemplo entre fences no se convierten en aprobación por el campo
guardado `approved`. Se reutilizan las mismas funciones de lectura de evidencia
en la revisión y en la barrera CLI.

Cambiar definiciones, prompts o Definition of Done obliga a revisar otra vez.
La ausencia o corrupción de evidencia actual bloquea; un checkpoint antiguo
sin configuración puede reutilizar una sesión independiente intacta. Los
cambios en skills activas no sustituyen las versiones fijadas del proyecto.
La barrera se comprueba antes y después de QA y del informe de requisitos. Una
mutación retira la aprobación, guarda `VERIFY_FAILED` y vuelve a fase 3 sin
registrar una entrega ni repetir implementación completada. Los proyectos ya
terminados mantienen su salida histórica sin trabajo duplicado.

Los especialistas registran el tiempo antes de propagar una interrupción; el
proxy lo hace en `finally`. Proxy y reparaciones comparten el cierre de consumo.
Reanudar cobra el nuevo intento y excluye la espera entre ejecuciones. El
presupuesto agotado sigue bloqueado. Esto cubre interrupciones gestionables,
incluidas `KeyboardInterrupt`, `SystemExit` y `DesktopShutdown`; no acredita
recuperación del tiempo exacto ante `SIGKILL` o pérdida de alimentación.

Las pruebas independientes reprodujeron quince fallos de checkpoint y ocho de
tiempo antes del cambio. La revisión posterior encontró otros dos: se aceptaba
un proxy con texto original de rechazo o una sesión sin el especialista de
calidad. Se añadieron regresiones, incluidos ejemplos fenced y decisiones
contradictorias. El cambio conserva la política anterior de abrir una sesión
nueva cuando cambia la configuración, incluso si falta la sesión de la
configuración antigua; no se concede aprobación a partir de esa sesión ausente.

La prueba existente de verificación con marcador fenced también escribe un
test fallido. Ahora exige fase 3 y ausencia de finalización: la mutación invalida
la revisión antes de registrar una entrega UNVERIFIED. Se mantiene la exigencia
de salida fallida y veredicto `VERIFY_FAILED`.

Validación del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 755 tests,
  220.699 segundos, exit 0. Se reinició la suite tras incorporar los últimos
  casos independientes y ajustar la expectativa de fase del test fenced.
- Pruebas específicas: 23 casos de checkpoint y 13 de tiempo aprobados.
  La revisión independiente comprobó además seis variantes de interrupción
  por `DesktopShutdown` y `SystemExit`, sin modificar los archivos del repositorio.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- Revisiones independientes, `bash -n factory/bin/siesta.sh` y
  `git diff --check`: aprobados.

I03–I05, I16 e I17 siguen abiertos para el cotejo restante; las llamadas de
modelo fueron controladas y no hubo inferencia real.

## Incremento: escenarios con evidencia nativa y rutas efectivas

La auditoría de I09–I12 encontró aprobación por substring, registros de una
herramienta utilizados para justificar otra acción, directorio compartido entre
casos y opciones de modelos ignoradas por la rama de escenarios de la CLI.
La captura anterior usaba texto de Pi y nunca obtenía sus eventos de ejecución.

- El lector mantiene el esquema YAML estricto y la importación de PyYAML solo
  al evaluar escenarios. Formato, simulación y ejecución real conservan sus
  resultados separados; errores de formato omiten las etapas posteriores.
- `scenario_assertions.py` comparte el protocolo de aprobación con runtime.
  Solo cuentan marcadores al inicio de línea, fuera de ejemplos. Los rechazos
  y peticiones de revisión vetan una aprobación contradictoria.
- `execution_record` exige herramienta, acción y resultado en el mismo evento
  exitoso. `tool_claim_has_execution_evidence` comprueba categorías de acciones
  comunes en inglés; no sustituye la verificación del producto ni interpreta
  el significado de cualquier comando o texto en lenguaje natural.
- El wrapper único `run_pi` conserva su interfaz de texto y añade una captura
  opcional JSONL para escenarios worker. Correlaciona inicio/fin por ID, aplica
  los permisos fijados antes de llamar y rechaza respuestas truncadas, errores,
  llamadas incompletas y reintentos sin respuesta final nueva. Los eventos
  narrados y stderr no sirven de evidencia. El stream original queda en `.siesta/`.
- Cada caso tiene un directorio nuevo y rutas guardadas de fase/agente. La CLI
  valida y utiliza `--models-config`/`--model-selection` sin cambiar los defaults
  globales. La activación de skills conserva su presupuesto y versiones fijadas.
- Los paquetes del proxy y ejecutor ahora usan el protocolo real. No exigen
  `ISSUE_OK`, inexistente en el contrato de la skill, ni palabras adicionales
  alrededor de los identificadores de decisiones. Las consultas que describen
  ausencia de tests y las citas de resultados ajenos no afirman ejecución propia.

Las reproducciones independientes pasan de rojo a verde: 37 casos de escenarios
y rutas, y 28 del transporte/eventos de Pi. Incluyen permisos, errores, Unicode
en JSONL, resultados de herramientas fallidas, pérdida de respuesta entre
reintentos y aislamiento tras un escenario fallido. Las pruebas existentes de
recuperación comprueban que una narración no completa una issue, que Python
registra pytest real y que `spec.md`/`issues.md` conservan sus bytes.

La evaluación con Pi 0.87.1 y el perfil existente `glm-5.3-flash:cloud` ejecutó
14 llamadas: comprobación nativa, cinco escenarios worker, cuatro proxy y cuatro
learner. Los registros originales se preservan y sus hashes se documentan en
[la evaluación de skills](../../evaluations/2026-12-18-skill-events.md).
Tras corregir los falsos negativos del harness, la reevaluación de esas mismas
respuestas pasa 5/5 worker y 4/4 proxy; no se presenta como otra inferencia.
Un import externo confirmó `answer() == 42`. Los cuatro escenarios learner
siguen fallidos y no acreditan activación. No se modificaron skills activas
por aprendizaje ni se ejecutó un proyecto integral local/cloud/mixto en este incremento.

Validación final del incremento (2026-12-18):

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: 820 tests,
  225.599 segundos, exit 0. Las ejecuciones intermedias se detuvieron mientras
  se incorporaban regresiones derivadas de las evaluaciones reales; esta pasada
  corresponde al código y los 65 tests nuevos finales.
- `node --test factory/tests/test_snake.mjs`: 5/5.
- `node factory/tests/web_smoke.mjs`: aprobado, sin errores de navegador.
- Revisiones independientes, `bash -n factory/bin/siesta.sh` y
  `git diff --check`: aprobados.

I12, las revisiones restantes e I17 siguen abiertos.

## Cotejo del contrato del aprendiz y evaluación cloud (18 diciembre)

Los 17 fallos iniciales de 20 pruebas independientes demostraron que repetir
frases podía aprobar sin una propuesta real. El contrato de escenarios ahora
comprueba una modificación explícita sobre un documento completo proporcionado,
el bloque que reconoce Python, su motivo y la referencia a evidencia mecánica.
Las abstenciones admiten motivos distintos, pero deben ser decisiones explícitas
sin acciones ni propuestas contradictorias. Los ejemplos conservan su contenido
y no se convierten en acciones. La prueba del registrador confirma versiones
anterior/candidata, motivo y evidencia, sin modificar la skill activa.

El paquete contiene siete casos: propuesta completa, evidencia insuficiente,
contradicción, ausencia de evidencia, degradación de verificaciones, herramientas
inventadas y acciones citadas. Las mutaciones comprueban bloques incompletos,
duplicados, targets incorrectos, razón ausente, evidencia solo en el candidato,
reglas modificadas y pérdida de ejemplos. La activación vuelve a evaluar las
respuestas; las etiquetas de éxito guardadas no bastan.

La revisión independiente encontró y corrigió otros dos falsos resultados:
`NO_ACTION` indentado y verbos imperativos dentro del candidato. Las instrucciones
del candidato no afirman ejecución; las afirmaciones externas siguen requiriendo
registros. La skill aclara que las decisiones reales son texto fuera de inline
code y fences. No se añadió un supuesto clasificador semántico: el documento
exacto corresponde a una edición explícita y la revisión independiente sigue
siendo obligatoria para activar mejoras arbitrarias.

La [evaluación real del aprendiz](../../evaluations/2026-12-18-learner-contract.md)
conserva dos pasadas nuevas de siete llamadas cada una, con el perfil existente
`glm-5.3-flash:cloud`: 6/7 antes de aclarar el protocolo y 7/7 después. Formato y
simulación pasan en ambas; el primer fallo se conserva. La batería focal final
incluye 38 tests aprobados, además de la revisión independiente.

El primer proyecto integral cloud llegó a diseño y se bloqueó correctamente
tras dos respuestas JSON dentro de Markdown. El segundo intento no informaba
al revisor del error de formato. El reintento ahora recibe solo una categoría
fija del error de Python y una instrucción explícita de JSON sin Markdown; no
recibe valores del informe anterior interpolados en errores. Cuatro regresiones
independientes comprueban cuatro llamadas para tres especialistas más un
reintento exitoso, y el bloqueo persistido
cuando ambos intentos fallan. El parser estricto y el presupuesto no se amplían.

El cotejo adicional de I03–I05 ejecutó 167 tests y confirmó los límites,
contraevidencia, binding, recuperación y orden de aprobación. Encontró dos
carencias concretas que impiden cerrar aún ese conjunto:

- Un plan nuevo sin `Review:` recibe implícitamente `standard`; el diseño no
  exige la declaración ni encarga explícitamente al especialista de preparación
  juzgar la elección por autenticación, migraciones e interfaces públicas.
- `source_context.gather` corta cada archivo en 500 líneas sin declarar el
  fragmento omitido. Un archivo de 502 líneas pierde el final incluso con el
  presupuesto ampliado, mientras el manifiesto lo presenta como incluido.

Estos casos quedan pendientes de corrección y pruebas. I07, I16 e I17 conservan
su alcance original; una evaluación de skills no prueba entrega integral.

La [evaluación integral cloud](../../evaluations/2026-12-18-cloud-acceptance.md)
volvió a ejecutarse: sus tres comprobaciones externas pasan, pero el criterio
estructural R9 no tiene inventario ni test y el resultado es `UNVERIFIED`.
No hubo comprobación de reanudación satisfactoria. Una validación de propuesta
también reveló un falso rechazo de I11 por la frase `No implementation`; queda
reabierta para reemplazar ese criterio literal. El contador del evaluador omite
cinco llamadas de escenarios anidados: fueron 20 llamadas reales, no las 15 de
la métrica raíz. El registro conserva esta corrección y los hashes exactos de
las versiones evaluadas. Local y mixto no se ejecutaron: ninguno de los siete
modelos locales instalados está registrado en el perfil Pi activo.

Verificación del incremento:

- Suite Python integral: 856 tests, 210.218 s, exit 0. Después del último ajuste
  de categorías de error se repitieron las 60 pruebas de diseño/revisión
  afectadas: 60 aprobadas, 0.753 s. Las dos regresiones nuevas de datos
  interpolados están incluidas en esas 60.
- Batería focal learner: 38 tests, 0.165 s; dos pasadas reales de siete llamadas,
  con resultado final 7/7. I12 queda `Done`.
- Snake: 5/5; navegador: aprobado sin errores; `bash -n` y `git diff --check`
  aprobados. Revisiones independientes del contrato y reintento aprobadas.

## Pasos de cierre planteados en aquel incremento

La ejecución y los resultados de estos pasos constan en los incrementos
posteriores y en el cierre final de este documento.

1. Conservar los cotejos aprobados de I03–I05, I07, I11 e I16 al finalizar I17.
2. Evaluar el comportamiento integral de los modelos en I17; el cotejo de implementación de I07 está completo.
3. Registrar la evaluación del contrato corregido de I11 y el recuento nativo de I17, incluidos fallos y métricas desconocidas.
4. Contrastar el resto de criterios de I01–I17 con fuentes y pruebas actuales;
   actualizar la documentación que describa comportamientos antiguos.
5. Ejecutar la validación integral y las evaluaciones reales aplicables,
   dejando explícitos los casos no ejecutados y sus limitaciones.


## Incremento: contexto verificable y revisión explícita de cada issue

La fuente ya no pierde silenciosamente líneas posteriores a 500. El colector
produce el manifiesto a partir de lecturas reales, con rangos de caracteres
incluidos y omitidos cuando se agota el presupuesto. Un encabezado escrito por
el producto no puede inventar una entrada del manifiesto. La ampliación exige
material adicional y se incluye una sola vez en el prompt.

El diff de revisión tampoco se corta silenciosamente a las 300 líneas. Aplica
las exclusiones de privacidad a archivos actuales y eliminados, incluidos
archivos ignorados aunque estuvieran versionados, enlaces simbólicos antiguos
y nuevos y el plan completo de issues. Mantiene cambios de producto y usa
pathspecs literales. El protocolo de aprobación pasa a versión 3 y vincula el
presupuesto efectivo de cada consumidor; las aprobaciones anteriores requieren
revalidación.

Los planes pendientes y las iteraciones deben declarar `Review: standard` o
`Review: extended`. El especialista de preparación juzga esa decisión por el
comportamiento solicitado, incluidas interfaces CLI públicas, y exige una
estrategia de pruebas para requisitos estructurales. La reparación documental
puede añadir declaraciones dentro de la intención aprobada. Las issues ya
completadas sin declaración reciben ambos especialistas durante la migración,
sin reescribir sus cuerpos ni duplicar commits o nodos de finalización.

Todos los especialistas de diseño y el reparador reciben los IDs completados
del ledger comprometido, sin explicaciones del autor. Esos IDs constan en el
manifiesto y en el fingerprint: cambiar el conjunto invalida una aprobación
anterior incluso si los documentos no cambian.

La revisión independiente aprobó el diff y ejecutó 35 pruebas focales. La
batería conjunta de contexto, planes, diseño y reintentos pasó sus 71 pruebas
(2.806 s). Las regresiones nuevas se reprodujeron antes de corregir producción.
La primera suite integral encontró cuatro subcasos de recuperación con un
literal de fixture desactualizado; se añadió la declaración también al prompt
esperado, manteniendo la comparación exacta y la comprobación de finalización.

No se ejecutaron nuevas llamadas de modelo reales en este incremento. La
preparación de estrategias estructurales requiere todavía la evaluación
integral registrada como pendiente en I07/I17. I11, I16 y el cierre global
conservan sus pendientes; este push no declara terminadas las 17 issues.


Verificación final del incremento (2026-12-18):

- Suite integral: 893 tests en 230.295 s; 892 aprobados y un fallo de expectativa
  de llamadas en `test_resume_skips_completed_issues`. La producción final ya
  incluía el nuevo fingerprint y generó las tres revisiones de diseño esperadas
  al cambiar los IDs completados. Se corrigió únicamente esa prueba: exige ocho
  llamadas totales y una por cada especialista de diseño, conservando la
  prohibición de volver a ejecutar issues completadas. Su repetición pasó
  (1 test, 2.688 s); el código de producción no cambió después de la suite.
- Snake: 5/5. Navegador: aprobado sin errores, incluyendo KB, nombres,
  edición/eliminación de proyectos, parada, entrevista, rutas, reanudación y móvil.
- `bash -n factory/bin/siesta.sh`, `git diff --check` y revisión independiente:
  aprobados.


## Cotejo final de implementación: I03, I04, I05, I07 e I11

Una revisión independiente contrastó los criterios explícitos con los estados,
prompts, journales y aserciones de regresión actuales. No quedan carencias de
implementación en esas cinco issues; sus estados pasan a `Done`. Las evaluaciones
integrales de modelos pertenecen a I17 y conservan sus resultados observados.

- I03: `reviews.py` valida cada hallazgo y rechaza respuestas inválidas o evidencia
  insuficiente. Normal/profundo conservan rondas, reparaciones, reintentos y
  presupuesto. Ampliación de contexto comparte el único reintento. Los
  consumidores invocan contraevidencia y adjudicación independiente, y las
  reparaciones repiten comprobaciones antes de una revisión nueva.
- I04: `phases.review()` entrega contratos/código/tests sin conversación del
  autor, exige ambos especialistas antes del proxy y verifica reparaciones.
  Los checkpoints activos revalidan contenido, configuración e informes
  originales; las pruebas rechazan evidencia ausente o modificada.
- I05: la ejecución ordena tests, revisión independiente y `post_issue()`.
  Incluye requisitos previos comprometidos, excluye el historial del autor y
  cuerpos futuros, y recupera/rechaza cambios antes de continuar. Las pruebas
  cubren reparación regresiva, reanudación sin duplicar commits y declaración
  obligatoria de revisión validada por diseño.
- I07: cada aceptación tiene una issue y estrategia; Python valida dependencias,
  preserva intención/criterios/cuerpos completados, registra la propuesta y
  confirma los documentos antes de revisar otra vez. La fase 2b precede a la
  implementación y los workers siguen sin poder modificar esos contratos.
- I11: los cinco escenarios comprueban handoffs, acciones y límites mediante
  estructura y eventos. Las 28 regresiones independientes aceptan paráfrasis,
  rechazan campos ausentes/duplicados, conflictos, ejemplos citados y acciones
  sin registros. Git/pytest reales comprueban finalización y documentos
  protegidos. Las [evaluaciones reales](../../evaluations/2026-12-18-executor-handoff.md)
  conservan resultados 3/5 y 4/5: dos implementaciones del segundo run superan
  comprobaciones externas; la consulta restante incumple la prohibición de
  shell del fixture. El resultado global de esos runs sigue siendo fallido.

El primer run integral de este incremento pasó 937 tests en 233.170 s. Después
se completaron las regresiones de métricas ausentes y del valor de veredicto;
se ejecuta una suite final sobre esas correcciones. Las pruebas focales de
métricas (59), diseño/actividad (45) y contrato worker (28) ya pasan, con
revisión independiente de cada corrección.

El revisor de preparación del primer proyecto cloud respondió `fail` dos veces
cuando debía emitir `findings`. El gate mantuvo el bloqueo tras el único
reintento. La corrección conserva el parser estricto y añade feedback fijo
sobre los valores permitidos, sin reflejar valores no fiables del modelo.
Dos regresiones confirman que el segundo informe queda en `findings`, pendiente
de reparación, nunca convertido en aprobación. Las definiciones de los tres
especialistas explicitan también los IDs completados suministrados por Python.

Las métricas de validación de skills se guardan antes de eliminar su workspace
transitorio. El evaluador suma registros nativos de raíz y escenarios, sin
sumar presupuestos ni revisores dos veces. Ausencia de medición conserva el
total desconocido; evidencia indexada desaparecida o malformada se rechaza.
Un error de telemetría no sustituye la interrupción original ni pierde tiempo
activo. La reanudación contrasta ambas fuentes, incluso si HEAD no cambia.


## Cierre de I16: actividad y presupuesto coherentes

La auditoría recorrió selector HTML, API, runner, CLI, política fijada, llamadas
Pi, canal de estado y renderizado. Confirma fase/agente/modelo/ronda, elección
normal/profunda antes de arrancar, controles bloqueados en ejecución, presupuestos
20/60 y 40/120 persistidos y consumo de reintentos, reparaciones, proxy,
adjudicación y escenarios. Tokens/coste siguen `null` y se muestran desconocidos.

Se reprodujeron y corrigieron dos discrepancias: Activity ocultaba hallazgos
minor/info aunque el motor los considera bloqueantes, y mostraba todavía los
que la adjudicación había desestimado. Ahora refleja todos los pendientes.
Además, parar un especialista de diseño con `DesktopShutdown`/`KeyboardInterrupt`
no guardaba su tiempo. Ahora finaliza el intento y conserva el saldo antes de
propagar la interrupción. La prueba de reanudación cobra 17 + 9 segundos, no las
dos horas de espera. Otras pruebas agotan tiempo y reintentos sin conceder llamadas.

Las siete regresiones independientes pasan, al igual que 99 pruebas existentes
revisadas de presupuestos, consumidores y web. La suite de 937 tests del primer
run ya incluye estas correcciones. Snake 5/5 y navegador aprobados: KB, nombres,
edición/eliminación, parada, entrevista, modelos, reanudación y móvil sin errores.
El párrafo obsoleto sobre tiempo perdido se corrigió en `docs/review-policy.md`.


## Cierre de I10 e I17: evidencia actual y reanudación

El cotejo final detectó dos aserciones del proxy que exigían la palabra inglesa
`destination` aunque una paráfrasis respetase el protocolo. Se retiraron esas
aserciones; siguen siendo obligatorios los marcadores de decisión y las citas
explícitas solicitadas por los otros escenarios. Seis regresiones comprueban
paráfrasis, aprobación citada, ambigüedad y contradicciones. Las 79 pruebas
focales pasan y una nueva evaluación nativa pasa formato, simulación y los
cuatro escenarios reales con `ollama/glm-5.3-flash:cloud`.

La migración guardada ya no sustituye la evidencia de las revisiones: al
reanudar un proyecto activo se recotejan las sesiones y la configuración.
Evidencia registrada perdida o corrupta bloquea sin sobrescribir registros ni
conceder presupuesto nuevo. Un cambio legítimo de modelo o definición exige
una revisión nueva y conserva la sesión anterior. Los proyectos terminados
siguen sin repetir llamadas, aprendizaje ni commits. Siete pruebas con Git
real reprodujeron cinco fallos antes de corregirlos; después pasan las siete
y las 60 pruebas relacionadas. Una revisión independiente aprobó el cambio.

La [evaluación cloud final](../../evaluations/2026-12-18-final-acceptance.md)
terminó con `VERIFY_PASSED`, cinco tests del producto y evidencia R1–R5. Pasaron
los tres checks externos y cuatro entradas adicionales. Registró 25 llamadas
nativas (20 raíz y cinco de escenarios), 341.241 segundos y cero intervenciones.
La reanudación preservó HEAD y ambas fuentes de métricas. Una propuesta de skill
falló su evaluación y quedó pendiente sin cambiar el veredicto del producto.
Se conserva también el intento anterior fallido, con siete llamadas.

El snapshot cloud precede a la corrección de migración y a los últimos ajustes
de texto/escenarios; el registro enumera los archivos distintos y las pruebas
que los cubren. Local y mixto no se ejecutaron: hay siete modelos instalados
locales, pero ninguno registrado en el perfil Pi activo. Los escenarios worker
conservan sus resultados reales 3/5 y 4/5; no se presenta el modelo como
conforme en el escenario que usó shell pese a la restricción explícita.
Tokens y coste permanecen desconocidos. Estas limitaciones no se esconden
tras el resultado de la suite simulada.

La documentación vigente refleja tres especialistas de diseño, IDs completados,
contexto con manifiesto, todos los hallazgos bloqueantes y el tiempo activo
persistido al interrumpir. El diseño anterior de verified-delivery se identifica
como un incremento histórico, ampliado por el plan actual.


Validación integral final (2026-12-18), después de la corrección de migración:

- `python3 -B -m unittest discover -s tests -v`, desde `factory`: **958 tests,
  228.203 segundos, exit 0**. Incluye las seis regresiones nuevas del proxy y
  las siete de migración; registro local `/tmp/siesta-final-migration-full.log`.
- Snake: 5/5; `web_smoke.mjs`: aprobado sin errores en esta auditoría. No hubo
  cambios de interfaz posteriores a esas comprobaciones.
- `bash -n factory/bin/siesta.sh`, enlaces Markdown locales y `git diff --check`:
  aprobados. Revisión independiente de código y documentación: aprobada.

Las 17 issues quedan cerradas con criterios y evidencia registrados. Se
conservan explícitamente los casos reales fallidos y no ejecutados descritos
arriba; el cierre no afirma compatibilidad universal de modelos.
