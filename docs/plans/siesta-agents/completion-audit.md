# Auditoría de cierre del objetivo — 18 de diciembre de 2026

Base inspeccionada: `a2867a3`, con árbol limpio. El cierre histórico de las 17
issues no prueba por sí solo el cumplimiento actual. El objetivo permanece
activo: hay discrepancias entre el contrato común y sus consumidores.

## Cobertura inspeccionada y trabajo pendiente

| Issue | Evidencia localizada | Resultado de esta auditoría |
|---|---|---|
| I01 | `agents.py`, `pi.py`, `test_agents.py`, `test_native_isolation.py` | Cotejo de aceptación completo: definición cargada por llamada, permisos Python, errores explícitos y aislamiento nativo. |
| I02 | `model_selection.py`, CLI, `test_model_selection.py` | Implementación y pruebas existentes; pendiente cotejo completo. |
| I03 | `reviews.py`, `test_reviews.py`, `test_review_budget.py` | Motor común existente; su integración no cubre todas las revisiones. |
| I04 | Revisión final en `phases.py`, pruebas de recuperación | Usa el motor común; pendiente cotejo completo. |
| I05 | `issue_reviews.py`, pruebas de recuperación | Usa el motor común; pendiente cotejo completo. |
| I06 | `intent_review.py`, `test_intent_review.py` | Reabierta: los intentos no se persistían antes de llamar y se reiniciaban al reanudar. Corrección de persistencia en este incremento; queda integrar política y presupuesto común. |
| I07 | `design.py`, `design_session.py`, `test_design.py` | Integrada con el motor común: política profunda, hallazgos estructurados, presupuestos y migración conservadora. Sigue pendiente el cotejo final junto a sus dependencias. |
| I08 | `skill_versions.py`, `learn.py`, sus tests | Implementación y pruebas existentes; pendiente cotejo completo. |
| I09 | `skill_scenarios.py`, `evaluate.py`, sus tests | Implementación y pruebas existentes; pendiente cotejo completo. |
| I10 | Escenarios y `TEST.md` de `human-proxy` | Artefactos existentes; pendiente cotejo completo. |
| I11 | Escenarios y `TEST.md` de `issue-executor` | Artefactos existentes; pendiente cotejo completo. |
| I12 | Escenarios y `TEST.md` de `factory-learner` | Artefactos existentes; pendiente cotejo completo. |
| I13 | `skill_activation.py`, `test_skill_activation.py` | El revisor hace dos intentos locales, sin sesión común persistida. Verificar integración de límites y política antes de aceptar el cierre. |
| I14 | `model_catalog.py`, `test_model_catalog.py` | Implementación y pruebas existentes; pendiente cotejo completo. |
| I15 | `model_picker.mjs`, adaptador web, `model_selection.py` | Reabierta: guardar una selección con historial de revisiones ilegible modifica la selección antes de fallar; la invalidación posterior no se ejecuta. |
| I16 | `reviews.py`, `events.py`, frontal | El diseño ya consume el presupuesto común y honra la política profunda. Quedan intención y revisión de skills. |
| I17 | `migration.py`, evaluaciones de noviembre, documentación | Reabierta por las dependencias anteriores. Las evaluaciones existentes registran bloqueos y revisiones anteriores, no una ejecución satisfactoria de la revisión actual. |

Los estados «pendiente cotejo completo» no son aprobaciones. El cierre requiere
inspeccionar criterios, código y evidencia correspondientes, no solo comprobar
que existen tests o que la suite termina en verde.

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
sin perder la revisión ni las invalidaciones tras una interrupción. Pendiente
de corregir en un incremento separado de la revisión de diseño.

## Siguientes pasos de cierre

1. Corregir la transición de modelos y su invalidación cuando el historial
   esté dañado o una escritura quede interrumpida.
2. Conectar intención y revisión de skills al mecanismo común sin
   perder límites ni evidencia al migrar sus registros anteriores.
3. Validar política profunda, presupuestos, reintentos, contexto y reparaciones
   en los consumidores reales, además de los tests del motor aislado.
4. Contrastar el resto de criterios de I01–I17 con fuentes y pruebas actuales;
   actualizar la documentación que describa comportamientos antiguos.
5. Ejecutar la validación integral y las evaluaciones reales aplicables,
   dejando explícitos los casos no ejecutados y sus limitaciones.
