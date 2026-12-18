# Auditoría de cierre del objetivo — 18 de diciembre de 2026

Base inspeccionada: `a2867a3`, con árbol limpio. El cierre histórico de las 17
issues no prueba por sí solo el cumplimiento actual. El objetivo permanece
activo: hay discrepancias entre el contrato común y sus consumidores.

## Cobertura inspeccionada y trabajo pendiente

| Issue | Evidencia localizada | Resultado de esta auditoría |
|---|---|---|
| I01 | `agents.py`, `pi.py`, `test_agents.py`, `test_native_isolation.py` | Implementación y pruebas existentes; pendiente cotejo completo de aceptación. |
| I02 | `model_selection.py`, CLI, `test_model_selection.py` | Implementación y pruebas existentes; pendiente cotejo completo. |
| I03 | `reviews.py`, `test_reviews.py`, `test_review_budget.py` | Motor común existente; su integración no cubre todas las revisiones. |
| I04 | Revisión final en `phases.py`, pruebas de recuperación | Usa el motor común; pendiente cotejo completo. |
| I05 | `issue_reviews.py`, pruebas de recuperación | Usa el motor común; pendiente cotejo completo. |
| I06 | `intent_review.py`, `test_intent_review.py` | Reabierta: los intentos no se persistían antes de llamar y se reiniciaban al reanudar. Corrección de persistencia en este incremento; queda integrar política y presupuesto común. |
| I07 | `design.py`, `test_design.py` | Reabierta: tres rondas fijas y una sola ronda limpia, incluso en profunda; informes con cadenas en vez de hallazgos estructurados. |
| I08 | `skill_versions.py`, `learn.py`, sus tests | Implementación y pruebas existentes; pendiente cotejo completo. |
| I09 | `skill_scenarios.py`, `evaluate.py`, sus tests | Implementación y pruebas existentes; pendiente cotejo completo. |
| I10 | Escenarios y `TEST.md` de `human-proxy` | Artefactos existentes; pendiente cotejo completo. |
| I11 | Escenarios y `TEST.md` de `issue-executor` | Artefactos existentes; pendiente cotejo completo. |
| I12 | Escenarios y `TEST.md` de `factory-learner` | Artefactos existentes; pendiente cotejo completo. |
| I13 | `skill_activation.py`, `test_skill_activation.py` | El revisor hace dos intentos locales, sin sesión común persistida. Verificar integración de límites y política antes de aceptar el cierre. |
| I14 | `model_catalog.py`, `test_model_catalog.py` | Implementación y pruebas existentes; pendiente cotejo completo. |
| I15 | `model_picker.mjs`, adaptador web, pruebas de navegador | Implementación y pruebas existentes; pendiente cotejo completo. |
| I16 | `reviews.py`, `events.py`, frontal | Reabierta: intención, diseño y revisión de skills no cargan el presupuesto común; el gate de diseño tampoco honra la política profunda. |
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

## Siguientes pasos de cierre

1. Conectar intención, diseño y revisión de skills al mecanismo común sin
   perder límites ni evidencia al migrar sus registros anteriores.
2. Validar política profunda, presupuestos, reintentos, contexto y reparaciones
   en los consumidores reales, además de los tests del motor aislado.
3. Contrastar el resto de criterios de I01–I17 con fuentes y pruebas actuales;
   actualizar la documentación que describa comportamientos antiguos.
4. Ejecutar la validación integral y las evaluaciones reales aplicables,
   dejando explícitos los casos no ejecutados y sus limitaciones.
