---
slug: pro-log-014-devoluciones
title: Procedimiento de Devoluciones y Notas de Crédito (PRO-LOG-014)
category: logistica
allowed_roles: [vendedor, supervisor, direccion]
confidentiality: internal
output_format: docx
summary: Plazos máximos de devolución para productos secos y frescos, formulario FR-DEV-03, niveles de aprobación por monto y requisitos de cadena de frío.
---
# 1. Objeto y Alcance del Procedimiento PRO-LOG-014

## 1.1 Finalidad operativa

El procedimiento PRO-LOG-014 regula la recepción, verificación física, retiro domiciliario y emisión de Notas de Crédito por devoluciones de mercadería comercializada por Distribuidora Mayorista del Sur S.A. Es de cumplimiento obligatorio para Vendedores, Supervisores comerciales, choferes de reparto, receptores de Logística Inversa y Administración de Facturación.

## 1.2 Tipos de devolución contemplados

Se distingue entre rechazo parcial en puerta (cuando el cliente detecta faltantes, roturas de transporte o error de surtido en el acto mismo de la descarga frente al chofer) y devolución diferida post-entrega (cuando el cliente solicita el retiro de cajas ya ingresadas a su depósito dentro de los plazos habilitados por este reglamento).

# 2. Plazos Máximos de Reclamo según Tipo de Mercadería

## 2.1 Ventanas estrictas para productos frescos y productos secos

Todo pedido de devolución diferida debe registrarse formalmente en el sistema dentro de los plazos máximos contados desde la fecha de recepción firmada en el remito de entrega:

- Productos frescos y refrigerados (categoría Frescos con cadena de frío): plazo máximo de 48 horas desde la entrega.
- Productos secos (categorías Almacén, Limpieza y Bebidas): plazo máximo de 10 días corridos desde la entrega.

Superados los 10 días corridos en productos secos o las 48 horas en productos frescos, el sistema rechaza la solicitud por extemporánea, salvo el caso de defecto de fábrica previsto en la sección 4.2.

## 2.2 Condiciones físicas exigidas para aceptar bultos secos

En las devoluciones de productos secos dentro del plazo de 10 días corridos, las cajas o packs deben encontrarse cerrados de origen, con sus fajas y etiquetas legibles, sin manchas de humedad, abolladuras de estiba propia del cliente ni escrituras con marcador sobre el envase primario. Logística Inversa audita cada bulto al arribar a plataforma antes de liberar la Nota de Crédito.

# 3. Circuito Documental y Niveles de Aprobación por Monto

## 3.1 Uso obligatorio del formulario FR-DEV-03

Toda gestión de devolución diferida requiere sin excepción la carga previa del formulario FR-DEV-03 (Solicitud de Devolución y Nota de Crédito) por parte del vendedor asignado a la cuenta. En el formulario FR-DEV-03 deben constar el número de factura original, el número de remito, los códigos SKU exactos, la cantidad de cajas o packs a retirar, el motivo tipificado y fotografías del lote cuando se invoque daño o desvío de calidad.

## 3.2 Matriz de aprobación según importe total de la devolución

La autorización del formulario FR-DEV-03 antes de emitir la orden de retiro logístico depende del monto total bruto valorizado al precio de la factura original:

| Monto total de la devolución | Rol que aprueba en sistema | Plazo de resolución |
| --- | --- | --- |
| Hasta $500.000 inclusive | Vendedor + validación física de Logística Inversa | Dentro de las 24 h hábiles |
| Más de $500.000 y hasta $2.000.000 | Aprobación obligatoria del Supervisor comercial | Dentro de las 48 h hábiles |
| Más de $2.000.000 | Supervisor comercial + conformidad de Dirección | Dentro de las 72 h hábiles |

En consecuencia, cualquier devolución cuyo valor supere los $500.000 no puede ser aprobada únicamente por el vendedor: requiere la aprobación formal del Supervisor comercial sobre el formulario FR-DEV-03 en el ERP antes de coordinar el retiro del camión.

## 3.3 Emisión de la Nota de Crédito

Una vez aprobado el formulario FR-DEV-03 según el tramo de monto que corresponda y verificado el ingreso físico conforme en el sector de Logística Inversa del depósito central, Facturación emite la Nota de Crédito electrónica dentro de las 48 horas hábiles siguientes. El crédito se imputa automáticamente a la factura original o queda disponible a favor en la cuenta corriente del cliente.

# 4. Excepciones Críticas: Cadena de Frío y Defectos de Fábrica

## 4.1 Excepción y requisito excluyente para cadena de frío

Por razones bromatológicas y de trazabilidad sanitaria, la devolución de productos sometidos a cadena de frío (categoría Frescos) dentro de las 48 horas de recibidos solo se acepta si existe registro de temperatura en el remito firmado al momento de la entrega original y si el comercio acredita conservación continua en cámara entre 2 °C y 6 °C. Si el remito no cuenta con registro de temperatura asentado o se constata corte de frío en el local del cliente, la devolución se rechaza de plano.

## 4.2 Excepción sin límite de plazo por defecto de fábrica

Quedan exceptuados del tope de 48 horas y del tope de 10 días corridos los reclamos motivados en defecto de fábrica o vicio oculto de elaboración (por ejemplo, envases sellados con falla de hermeticidad de origen, cuerpos extraños o retiro preventivo de lote comunicado por el fabricante), siempre que el producto no haya superado su fecha de vencimiento impresa. En estos casos se confecciona igualmente el formulario FR-DEV-03 adjuntando número de lote y foto de la etiqueta para recupero directo con el proveedor.

# 5. Rechazos en Puerta y Costos de Logística Inversa

## 5.1 Procedimiento ante rechazo en el acto de entrega

Si durante la descarga el cliente rechaza bultos por rotura en tránsito o diferencia contra su orden de compra, el chofer asienta la novedad al dorso del remito con firma y sello del comercio y regresa los bultos en la misma hoja de ruta. Administración concilia el remito observado al cierre del día sin cobrar costo de flete de retiro.

## 5.2 Cargo por devolución comercial atribuible al cliente

Cuando una devolución de productos secos dentro de los 10 días corridos obedezca exclusivamente a error de cálculo o sobrestock del propio cliente (sin error de despacho de la distribuidora ni defecto de producto), el retiro se coordina en el próximo día habitual de reparto de su zona y aplica un cargo administrativo de reposición del 4% sobre el valor acreditado, que puede ser bonificado únicamente con firma del Supervisor comercial.

# 6. Seguimiento de la Gestión e Indicadores

## 6.1 Estados del trámite en el ERP

La solicitud recorre los estados Cargada, En aprobación, Retiro programado, En inspección y Cerrada. El vendedor recibe una notificación en cada cambio y es responsable de mantener informado al cliente. Una solicitud observada por falta de datos permanece en espera hasta que el vendedor complete la información requerida.

## 6.2 Destino de la mercadería recibida

Luego de la inspección, Logística Inversa clasifica cada bulto como apto para reingreso a stock, recuperable con reempaque o destinado a destrucción. La destrucción se documenta con acta firmada por Depósito y Calidad, y nunca se dona ni se vende al personal mercadería con observaciones sanitarias.

## 6.3 Reunión mensual de causas de devolución

Durante la primera semana de cada mes, Ventas, Depósito y Transporte revisan las causas más repetidas del período anterior. El encuentro termina con un responsable y una fecha por cada acción de mejora, que se controla en la reunión siguiente.
