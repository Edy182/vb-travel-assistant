# Evaluaciones del staff bot v2

Todo lo de esta carpeta corre **gratis** (no llama al modelo) salvo que se diga lo contrario.

| Archivo | Qué es |
|---|---|
| `casos_enrutador.json` | 89 casos del enrutador (`entender`): 45 reales de las trazas del 23 al 26 de septiembre de 2026, con nombres cambiados, y 44 escritos desde la especificación. Más 7 casos de atajos (botones) para pruebas de código |
| `validar_casos.py` | Comprueba la forma de cada caso y muestra la cobertura por solicitud y por grupo |
| `reglas.json` | Tabla regla-caso: cada regla confirmada de `docs/staff-bot/` con los casos que la ejercen |
| `validar_reglas.py` | Comprueba que cada caso citado exista y lista las reglas SIN CASO, las parciales y los conflictos |

```
python evals/staff_v2/validar_casos.py
python evals/staff_v2/validar_reglas.py
```

## Reglas del conjunto
- **Los casos reales se anonimizan** antes de entrar: nombres de clientes, teléfonos, ligas y nombres de archivo. Los datos originales
  viven solo en `respaldo_*/`, que git ignora (contienen datos reales de clientes; no se suben ni se pegan en chats).
- **Un caso nuevo cita su regla** en `reglas.json`. Una regla nueva o cambiada sin caso aparece como SIN CASO.
- **Las etiquetas de los casos escritos son propuesta de Claude;** las de los reales, también. Las revisan Edgar y Gisela.
- `decision` en un caso registra una decisión de especificación tomada al verlo; `parcial` en una regla dice qué le falta.
- Los casos `conv:` son de `evals/crm/casos_conversacion.json` (bot anterior) y se portan al bot nuevo. El de
  `sint_insiste_sin_dinero` contradice la especificación nueva y hay que cambiarlo o retirarlo.
