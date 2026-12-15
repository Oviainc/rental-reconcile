# Rental Reconcile: Location Relue

![Rental Reconcile](docs/banner.svg)

Un registro de conciliación de daños, cargos y uso de flota
para operadores independientes de alquiler de coches (idea
n.º 490 de la reserva de ideas del programa de ideas de
ingresos de OVIA). El margen de un operador se escapa por la
brecha entre el coche que salió, el coche que volvió y los
cargos que realmente se cobraron: daños discutidos de
memoria, cargos de peaje y multas que llegan semanas después
de que el arrendatario se ha ido, diferencias de combustible
y kilometraje nunca facturadas, y coches inmovilizados en el
lugar equivocado. Rental Reconcile lee los propios registros
del operador y cierra cada alquiler contra su propio
contrato. Produce un solo artefacto: un **registro fechado**
(Markdown y JSON) que contiene los alquileres cerrados sin
diferencias, los expedientes de daños abiertos, los cargos
emparejados y sin emparejar, los días de inactividad por
lugar, las alertas de vigencia de documentos, y los dólares
facturados al cierre que el trabajo manual en el mostrador
factura tarde o nunca.

Solo biblioteca estándar de Python. Solo local: archivos que
entran, archivos que salen, nada se envía a ninguna parte y
no se llama a ningún sistema de alquiler.

## Qué calcula

| Área | Regla |
|---|---|
| Kilometraje excedente | Kilómetros recorridos (odómetro de regreso menos odómetro de salida) menos los kilómetros que el contrato incluye, con piso en cero, tarifados a la tasa por kilómetro de la tarjeta de tarifas |
| Nivel de combustible o carga | Nivel de salida menos nivel de regreso, con piso en cero (un coche devuelto más lleno nunca recibe crédito), tarifado al precio unitario de combustible de la tarjeta de tarifas |
| Expedientes de daños | Un registro de regreso que lleva una marca que el registro de salida no lleva abre un expediente de daños que enumera exactamente esas marcas nuevas, con las palabras del propio registro de regreso |
| Emparejamiento de cargos | Un cargo de peaje, multa o estacionamiento se empareja con el alquiler del mismo coche cuyo período (se cuentan la fecha de inicio y la de fin) cubre la fecha incurrida; la fecha de recepción nunca participa |
| Uso de flota | En la ventana de observación (desde el inicio de alquiler más temprano hasta el fin de alquiler más tardío), los días alquilados se suman por coche; los días de inactividad son el resto, contados en el lugar donde el coche regresó por última vez |
| Vigencia de documentos | Los elementos por coche (inspección, registro, neumáticos, seguro) se comparan con la fecha del registro: vencido, o por vencer cuando el vencimiento cae en la fecha del registro o dentro de los 30 días siguientes |

La comparación de marcas de daños es determinista y está
documentada en `rental_reconcile/model.py`: las marcas se
separan por «;», se pasan a minúsculas, se les quitan los
acentos y se les compactan los espacios, de modo que la
misma marca escrita de dos maneras en el mostrador sigue
reconociéndose a sí misma. Las marcas nunca se fusionan más
allá de eso: «scratch: rear bumper» y «scratch: rear door»
siguen siendo marcas distintas, porque fusionarlas
inventaría un estado que los registros no prueban.

Regla de no invención: un campo que la entrada deja en
blanco permanece en blanco en el expediente. Una lectura de
odómetro ausente significa que la línea de kilometraje **no
se calcula** y el registro lo dice; nunca se lee como cero
kilómetros recorridos ni cero dólares adeudados. Un cargo
que ningún alquiler cubre se enumera como sin emparejar y
nunca se empareja a la fuerza con el alquiler más cercano,
porque una atribución equivocada factura al arrendatario
equivocado. Cuando dos alquileres de un mismo coche cubren
la fecha de un cargo, el alquiler que empezó antes lo toma y
el registro anota la superposición; un cargo se empareja
con un solo alquiler como máximo, de modo que ningún dólar
se cuenta dos veces.

## Formatos de entrada

Cuatro archivos, todos los formatos documentados campo por
campo en `rental_reconcile/model.py`.

**CSV de alquileres** (fila de encabezado requerida):

```
operator, rental_id, car_id, location_out, location_in,
renter_ref, start_date, end_date, status, km_included,
odo_out, odo_in, fuel_out, fuel_in, damage_out, damage_in
```

- `status`: `closed` una vez que el coche volvió y el
  contrato quedó saldado; cualquier otro valor se lee como
  todavía abierto, y los alquileres abiertos no reciben
  ningún cálculo de cierre.
- `km_included`: total de kilómetros que el contrato
  incluye. En blanco significa que la entrada no declara
  ningún tope, de modo que no se calcula ningún excedente.
- `fuel_out` / `fuel_in`: nivel de combustible o carga en la
  unidad propia del coche (litros, porcentaje, octavos de
  tanque), tal como se registró en el mostrador; la tarjeta
  de tarifas tarifa una unidad.
- `damage_out` / `damage_in`: marcas de estado separadas por
  «;», por ejemplo `scratch: rear bumper; dent: left front door`.
  En blanco significa que no se registró ninguna marca.

**CSV de cargos**:

```
operator, charge_id, car_id, charge_type, amount,
incurred_date, received_date
```

**CSV de documentos** (opcional):

```
operator, car_id, item, expiry_date
```

**Tarjeta de tarifas**, en JSON o en CSV clave,valor:

```json
{"per_km_rate": 0.30, "fuel_unit_price": 2.00}
```

Las tarifas son las del propio operador, leídas desde el
archivo propio del operador. Una tarifa que el archivo no
declara deja la línea de cierre correspondiente sin calcular
en lugar de tarifarla a una tasa supuesta.

## Ejecución

```
python -m rental_reconcile rentals.csv charges.csv \
    --rates rate-card.json --documents documents.csv \
    --out ./out --today 2026-12-13
```

`--documents` es opcional; sin él, el registro no lleva
ninguna sección de vigencia de documentos. `--today` fija la
fecha del registro y la cuenta regresiva de vigencias (por
defecto: la fecha real del día). Las filas se agrupan por
`operator`, y se escribe un par de registros (`.md` y
`.json`) por operador.

Demostración, sobre la cartera de ejemplo ficticia en
`samples/` (operador «Location Boreale», tarjeta de tarifas a
0,30 $ por kilómetro excedente y 2,00 $ por unidad de
combustible, fecha de registro 2026-12-13):

```
python -m rental_reconcile samples/rentals-sample.csv \
    samples/charges-sample.csv --rates samples/rate-card.json \
    --documents samples/documents-sample.csv \
    --out out --today 2026-12-13
```

Resultado: 6 alquileres leídos, 5 cerrados, **4 cerrados sin
diferencias**, 1 todavía abierto, **1 expediente de daños**
abierto, **3 cargos emparejados (103,75 $)**, **2 sin
emparejar (33,75 $)**, **66,00 $ facturados al cierre**
(30,00 $ de kilometraje, 36,00 $ de combustible), **41 días
de inactividad** en la ventana de 15 días (19 en el
aeropuerto de Montreal, 22 en la ciudad de Quebec), y 2
alertas de documentos (un registro vencido, un elemento de
neumáticos por vencer).

Pruebas: `python -m unittest discover -s tests` desde este
directorio. 40 pruebas cubren la aritmética de cierre, la
detección de daños, el emparejamiento y no emparejamiento de
cargos, los totales de días de inactividad por coche y por
lugar, las alertas de vigencia en los bordes de la ventana,
la validación de los cargadores, una flota limpia que
produce cero hallazgos, y las cifras de la demostración
anterior, de modo que el README y el registro nunca puedan
apartarse el uno del otro.

## Límites honestos

- **Solo entrada CSV.** Nada se conecta a una plataforma de
  alquiler, a un sistema de reservas ni a un procesador de
  pagos. Un flujo en vivo desde el sistema propio de un
  operador es una capa posterior.
- **Sin comparación de fotos.** La capa CUDA de la
  especificación, que compara los conjuntos de fotos de
  salida y de regreso en los regresos de una flota para
  premarcar las diferencias de estado, no está incluida. La
  detección de daños trabaja aquí solo sobre las marcas de
  estado escritas, exactamente como quedaron registradas.
- **Una persona inspecciona cada expediente de daños.** El
  registro reúne el expediente a partir de los dos registros
  de estado; no decide nada sobre responsabilidad, costo de
  reparación ni lo que un arrendatario debe por un daño.
- **El emparejamiento vale solo lo que valen los
  registros.** Un cargo incurrido durante un alquiler que la
  entrada no contiene, o contra un identificador de coche
  escrito de otra manera en los dos archivos, termina en la
  lista de sin emparejar para que una persona lo ubique. Es
  deliberado: el registro prefiere enumerar un cargo sin
  atribuir antes que facturarlo al arrendatario equivocado.
- **El uso de flota es aritmética de ventana, no verdad de
  disponibilidad.** Los días que un coche pasó en limpieza,
  reparación o retención por daños cuentan como inactivos a
  menos que el archivo de alquileres diga lo contrario; el
  registro totaliza lo que los registros muestran y etiqueta
  la ventana que usó.
- Las decisiones de alquiler, precios y flota permanecen con
  el operador, nunca con la máquina.
