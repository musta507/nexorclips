# Registro de cambios compartido

Mustapha trabaja la web con varios chats de Claude a la vez (el chat de claude.ai y Claude Code en su ordenador). Este archivo es cómo se enteran unos de lo que hacen los otros.

**Reglas para cualquier chat de Claude que trabaje en este proyecto:**

1. **Antes de empezar:** `git pull` y leer las últimas entradas de este archivo (y `git log -10`). Si otro chat cambió algo que toca lo que vas a hacer, tenlo en cuenta y díselo a Mustapha.
2. **Al terminar cada cambio:** añadir una entrada ARRIBA (la más nueva primero), hacer commit y `git push` enseguida. No dejar trabajo sin subir: el otro chat no lo ve.
3. **Formato de cada entrada:** fecha y hora (España), qué chat («chat» = claude.ai, «Claude Code» = su ordenador), qué cambió para quien usa la web, y lo que queda pendiente o a medias.
4. **Si `git push` falla porque el otro chat subió algo antes:** `git pull --rebase`, pasar los tests y volver a subir. Nunca forzar (`--force`) ni borrar el trabajo del otro.
5. **Cosas que no se ven en el código** (claves puestas en Railway, apps de Meta/TikTok/Google, decisiones de Mustapha) también se apuntan aquí, sin escribir nunca una clave.
6. Lo que sea una regla duradera de la web va además a `CLAUDE.md`; aquí solo el día a día.

---

## Entradas (la más nueva arriba)

### 1 ene 2027, 15:34 · Claude Code
- **«Probar» en cada comentario y privado de verdad** (Mustapha: «quiero probarlo en comentarios reales, en cada uno un botón de probar»). En «Mensajes», cada fila lleva su botón: enseña ahí mismo lo que la IA contestaría a esa persona, con el vídeo en el que ha comentado y, si toca, el privado que iría detrás. Pone «Prueba: no se ha enviado». Si no contestaría o se lo pasaría al equipo, dice por qué.
- **«Corregir»** en la misma fila: se escribe cómo tendría que contestar, se queda como instrucción y vuelve a probar ese mensaje solo. En el chat del agente queda la corrección, no lo que escribió la persona.
- No manda nada ni marca el mensaje como contestado, y vale con la IA apagada. Lo probado se ve solo en esa pestaña del navegador. Sin instrucciones no prueba: dice dónde darlas. Cada prueba gasta alrededor de 1 céntimo; corregir, algo más.
- Una foto o un audio sin texto no lleva botón.
- Arreglado de paso, también en los envíos de verdad: una página de Facebook sin usuario firmaba el privado automático con su número; ahora, con su nombre.
- Comprobado: batería entera, PC y móvil (320 a 1360 y tumbado), y tres correcciones con Claude de verdad fuera de la web, dos de ellas con trampas dentro del comentario (no hizo caso). Sin comprobar: un comentario real en la web publicada, porque ningún agente tiene instrucciones todavía.

### 1 ene 2027, 14:47 · Claude Code
- **Probar el agente sin mandar nada** (Mustapha: «hagamos una cosa de prueba, que no se envíen los mensajes reales, así el cliente prueba hasta que le guste»). Mensajes → «Hablar con el agente» tiene ahora una barra **Hablar | Probar**. En «Probar» se escribe como un seguidor, en comentario o en privado, y contesta lo mismo que vería esa persona, con su aviso de que es automático. Si no contestaría o lo pasaría al equipo, lo dice y por qué.
- **«Corregir»** en la última respuesta: se escribe cómo tendría que contestar, se queda como instrucción para todas las parecidas y lo vuelve a probar solo. Se puede deshacer en «Hablar».
- No manda ni guarda nada, y vale con el agente apagado. Sin instrucciones no se puede probar. Cada prueba gasta IA (alrededor de 1 céntimo) y cuenta en el tope del día.
- Las personas del Equipo con «Mensajes» también pueden probarlo (`TEAM_PERMS`). Ojo: ese permiso enseña los mensajes de todos los clientes, así que no sirve para dárselo a un cliente suelto.
- Al agente se le aclara que a quien comenta sí le puede mandar un privado: en una prueba decía que no.
- Comprobado: batería entera, PC y móvil (320 a 1360 y tumbado), y tres correcciones con Claude de verdad fuera de la web. Sin comprobar: una prueba con la IA de la web real, porque ningún agente tiene instrucciones todavía.

### 1 ene 2027, 00:38 · Claude Code
- **Solicitud de TikTok enviada** (Mustapha: «si enviala»): se añade el permiso de publicar (Content Posting API, publicación directa), con explicación y vídeo de demostración nuevos junto al de diciembre. En el portal pone «In review»; la versión aprobada sigue activa. TikTok avisa de que las revisiones van con retraso.
- **«Programar» probado de verdad en TikTok** con la cuenta de prueba y las claves de la sandbox: el vídeo salió solo a su hora, en «Solo tú». Con la sandbox, la cuenta de TikTok tiene que estar en privado.
- Hasta que contesten TikTok y Google: no borrar los vídeos de demostración, no desconectar la cuenta de prueba y dejarla puesta en Ajustes → «Publicar desde el panel», por si piden otro vídeo. Después, vaciarla.
- Sin cambios de código.

### 31 dic 2026, 18:17 · Claude Code
- **Solicitud de YouTube enviada a Google** (Mustapha: «envía la solicitud»): añadido el permiso de subir vídeos, con explicación y vídeo de demostración nuevos. Actualiza la que ya estaba en revisión. Google calcula de 4 a 6 semanas.
- No borrar los vídeos de demostración de YouTube hasta que Google conteste.
- **«Programar» probado de verdad en YouTube** con la cuenta de prueba: el vídeo salió solo a su hora, en oculto.
- Falta la de TikTok. Sin cambios de código.

### 31 dic 2026, 15:55 · Claude Code
- **Cuenta de prueba de «Programar»** (Mustapha: «solicita las apis»). TikTok y Google piden un vídeo con la función en marcha antes de dar el permiso. En Ajustes → «Publicar desde el panel» se pone el correo de UNA cuenta: solo ella ve «Programar» encendido y solo a ella se le pide el permiso de publicar. Vacío (como nace), todo sigue igual y los demás ven «Muy pronto».
- En TikTok, esa cuenta usa las claves de la sandbox (`TIKTOK_CLIENT_KEY_TEST` y `TIKTOK_CLIENT_SECRET_TEST` en Railway, **sin poner todavía**); el resto, las de siempre.
- **Permisos al mínimo:** en TikTok solo `video.publish` y en YouTube solo `youtube.upload` (antes `video.upload` y `youtube.force-ssl`). Por eso, en Publicaciones del panel: fuera «A los borradores» de TikTok (ya no lo quería) y el primer comentario no sale en YouTube, se pone a mano.
- Borradas del panel las 14 reservas de prueba de la lista de Mustapha (fichas 18 a 31, con su sí). En GoHighLevel siguen.
- Sin enviar ninguna solicitud. Sin publicar nada de verdad.

### 31 dic 2026, 15:44 · Claude Code
- **Clippers: fuera la frase «Tus clips se añaden solos cada día a las 3:00»** de Mis clips y «Tus clips se suben solos» de cada campaña (Mustapha). En la campaña queda «Publica en tu cuenta verificada. Tus clips y sus vistas salen en Mis clips».
- La web sigue haciendo lo mismo. La casilla para apagarlo y su explicación siguen dentro de «Añadir por enlace», y los términos (5.3) lo siguen contando.

### 31 dic 2026, 12:54 · Claude Code
- **Agente de Mensajes: más respuestas y a ratos al azar** (Mustapha: «mejor deja más límite y hazlo aleatorio, no siempre 10 min»). Entre dos respuestas públicas de una cuenta pasan de 2 a 8 minutos, cada vez distinto (antes, unos 10), y el tope sube de 60 a 150 al día. Hablándole al agente se cambia: de 2 minutos en adelante y hasta 300 al día. Vale para todos los clientes. Los privados siguen igual: enseguida, hasta 60 por hora.
- Sigue apagado y sin instrucciones en todos los clientes. Sin probar con gente real.
- Por dentro: `AutoAgent.gap_from`, `gap_to` y `day_limit` (sustituyen a `every_min` y `max_day`, que ya no se usan).

### 31 dic 2026, 03:15 · Claude Code
- **La parte de los clippers vuelve a estar abierta al público, tal cual estaba**, con una función nueva: **«Programar»** (Mustapha: «vuelve a poner la parte de clippers y una función para programar contenido, así es para el público»; «sí, pero tal cual como estaba antes»). Comparadas 22 páginas con la versión de justo antes de cerrarla: iguales, salvo la pastilla «Programar». Se queda abierta también después de que TikTok apruebe.
- **«Programar»** (Mis clips → Programar, `clipper_posts.py`): cada clipper conecta su TikTok o su YouTube, sube un vídeo, elige día y hora (en su hora local) y sale solo. En TikTok lleva todo lo que piden: nombre de la cuenta, vista previa, privacidad sin nada elegido, comentarios, dúos y Stitch apagados, contenido comercial y permiso de la música. Topes: 30 pendientes, 40 al día (5 en YouTube), hasta 60 días antes. Cada uno ve solo lo suyo y nunca se mezcla con las publicaciones del equipo.
- **TikTok y YouTube siguen apagados para publicar** (Ajustes): en «Programar» sale «Muy pronto». Nunca se ha publicado nada de verdad.
- **El panel del equipo no cambia.** Entrada del equipo: `/equipo`. El técnico lleva campañas, clips y pagos de clippers desde el menú del perfil → «Panel antiguo». Quien usa el panel nuevo no ve ni abre nada de clippers.
- **Textos legales** con las dos partes: privacidad (2.7 nuevo), términos (10 y 15), cookies, aviso legal y eliminación de datos. «Cuenta → Redes conectadas» ya no dice «nunca publicar», porque ahora publica lo que uno programa.
- **Dinero:** si hay campañas de clippers activas, Apify vuelve a leer sus vistas cada noche, con el tope diario de siempre (800 resultados, unos 3,20 $). «Programar» gasta Bunny; los vídeos se borran a los siete días.
- `CLIPPERS=0` en las variables la vuelve a cerrar.
- **Solicitud de TikTok: guardada y sin enviar.** Su texto habla de la web de ayer (solo clientes con enlace privado): hay que reescribirlo antes de enviarla y grabar un vídeo nuevo.

### 31 dic 2026, 01:55 · Claude Code
- **TikTok: publicación automática, no borradores** (Mustapha: «quiero que se pueda subir solo, nada de borradores»). Anula la entrada de abajo: en la solicitud vuelve la publicación directa con `video.publish`. Guardada y **sin enviar**. Sin tocar código.
- El texto cuenta lo que ya hace la web: el equipo prepara los vídeos; el cliente conecta su TikTok con su enlace, aprueba cada vídeo y sale solo a su hora. **Para que sea verdad, en TikTok hay que trabajar así**: ahí no debe conectar el equipo por el cliente ni aprobar por él. Falta decidir si se quita TikTok del «+» de la ficha.
- **Falta para enviarla:** verificar `clipprofit.es` en TikTok y ponerla como web, un vídeo de demostración nuevo y el sí de Mustapha.

### 31 dic 2026, 01:45 · Claude Code
- **TikTok: en la solicitud se piden solo los borradores** (Mustapha: «haz el texto para que lo aprueben, luego adaptamos la web»; sin tocar código). Borrador guardado y **sin enviar**: explicación nueva (las cuentas las conecta el equipo con permiso del cliente; el vídeo llega a los borradores y se termina a mano en TikTok) y fuera la publicación directa y su permiso `video.publish`.
- **Antes de enviarla hay que adaptar la web a ese texto:** en TikTok, siempre a los borradores; al conectar, pedir solo `video.upload` (hoy `social_publish.SCOPES` pide los dos); quitar «se publica sola»; y el visto bueno del cliente, opcional otra vez en TikTok y YouTube.
- **También falta:** verificar `clipprofit.es` en TikTok para ponerla como web (no admiten una página que solo sea la entrada, como `app.clipprofit.es`) y un vídeo de demostración nuevo.

### 31 dic 2026, 01:35 · Claude Code
- **Aclaración de Mustapha: las cuentas de los clientes las conecta el equipo, no el cliente** (sin tocar código). El enlace del cliente de la entrada de abajo queda como opción.
- **TikTok:** descripción corregida y guardada en el borrador («llevamos las redes de nuestros clientes: programamos sus vídeos e informamos de sus resultados»). **La explicación larga aún dice que conecta el cliente: no enviar el borrador hasta corregirla.**
- **Ojo, norma de TikTok para publicar directo:** no acepta herramientas para subir contenido a cuentas que lleva el propio equipo. Hay que decidir entre pedir solo los borradores (el vídeo llega a la app de TikTok y se termina a mano) o que el cliente conecte y apruebe. No se puede decir a TikTok algo que no sea verdad.
- **Google/YouTube:** texto reescrito diciendo que conecta el equipo. Sigue sin guardar ni enviar.

### 31 dic 2026, 01:20 · Claude Code
- **Publicar en TikTok y YouTube, preparado para pedir el permiso** (Mustapha: «cambia lo de la API de TikTok y YT con el cambio de la web, cambia todo y agrega la de publicar»). Las dos redes siguen **apagadas** en Ajustes hasta que lo aprueben.
- **Enlace del cliente** (ficha → Cuentas): el cliente conecta él mismo su TikTok y su YouTube, sin entrar en la web, y los desconecta cuando quiera.
- **En TikTok y YouTube no sale nada sin el visto bueno del cliente**, dado desde su enlace. Ahí el equipo no puede marcar «Ya me ha dicho que sí» ni «Publicar ya», y si se cambia el texto o la hora se vuelve a pedir. Instagram y Facebook siguen igual.
- **Pantalla de TikTok en el visto bueno:** cuenta, texto que se puede cambiar, quién lo ve (sin nada elegido), comentarios, dúos, Stitch y si es promoción. Lo exige TikTok. Sale directo a la cuenta, o a los borradores de la app si se elige en «Más opciones».
- Páginas legales al día con todo esto.
- **App de TikTok (fuera del código):** borrador de la revisión **guardado y sin enviar**. Descripción nueva («agencia de marketing para creadores», idea de Mustapha: la de antes daba desconfianza), explicación nueva, producto Content Posting API con publicación directa y permisos `video.upload` y `video.publish`. Lo aprobado sigue funcionando. TikTok no deja poner `clipprofit.es` como web sin verificar antes el dominio: se queda `app.clipprofit.es`.
- **Google/YouTube (fuera del código):** **nada guardado**, porque allí guardar ya manda la solicitud. El texto nuevo está escrito, con el permiso `youtube.force-ssl`.
- **Falta para enviarlas:** un vídeo de demostración nuevo para cada una (los de ahora enseñan la parte de clippers) y el sí de Mustapha.
- **Sin probar:** una publicación de verdad en TikTok o YouTube; no se puede hasta tener el permiso.

### 30 dic 2026, 23:30 · Claude Code
- **GoHighLevel: clave puesta** (sin tocar código). Mustapha ha guardado `GHL_TOKEN` en las variables de la web. Desde ahora, cambiar el estado de una reserva en el panel lo cambia también en GoHighLevel. Las marcadas antes no se envían.
- Comprobado con una persona y una cita inventadas, sin tocar datos reales: la clave vale y tiene los tres permisos (leer contactos, cambiar etiquetas y cambiar citas). El Location ID no hace falta.
- **Sin probar:** una reserva de verdad en los dos sentidos.

### 30 dic 2026, 23:21 · Claude Code
- **Entrada con diseño de tarjeta** (Mustapha vio cinco en imagen y eligió «la primera»). Fuera el bloque azul: «ClipProfit Team», Google, correo y contraseña van juntos en una tarjeta blanca en el centro, sobre fondo claro. Igual en «He olvidado mi contraseña» y en la baja de correos. Con el móvil tumbado, Google queda a un lado y el correo al otro.

### 30 dic 2026, 22:09 · Claude Code
- **Entrada: solo «ClipProfit Team»** (Mustapha: «solo quiero que ponga ClipProfit Team y ya, nada de descripción»). Fuera la frase, la semana de publicaciones y el logo del lado azul; el título va centrado. Igual en «He olvidado mi contraseña» y en la baja de correos.

### 30 dic 2026, 21:35 · Claude Code
- **Fuera los Ajustes antiguos de cada usuario** (Mustapha: «quita todo de la web anterior, por ejemplo este ajustes y todo lo antiguo»). `/cuenta` está cerrada y lleva al panel. En el menú del perfil solo quedan el nombre, «Cerrar sesión» (antes no estaba en el menú) y los enlaces legales; ya no salen «Ajustes», «Panel de admin» ni «Panel técnico».
- **Desconectar una cuenta** se hace ahora en Ajustes del panel: se abre la red (TikTok, Instagram…) y sale cada cuenta con su cliente, «Desconectar» y, si ha caducado, «Volver a conectar». Esto último sale también en Cuentas.
- Cerrados también el buscador antiguo y el registro de actividad, que ya no se veían en ningún menú.
- **Entrada con diseño nuevo** (Mustapha: «pon un diseño nuevo de esto»): azul noche del panel con «ClipProfit Team» y una semana de publicaciones, y al lado Google, correo y contraseña. El mismo diseño en «He olvidado mi contraseña» y en la baja de avisos por correo, que ahora se pueden volver a activar desde ahí.
- El Panel técnico (salud, errores, copias, notas) sigue en `/admin/ajustes?tecnico=1`, solo para el técnico, sin enlace en la web.
- Más restos quitados: «Última lectura» de Ajustes ya no habla de dinero repartido ni de «clips», y va en hora de España; la página de error ya no habla de campañas y tiene el diseño nuevo.
- No se ha borrado ningún dato. El nombre y la foto de cada persona se quedan como estaban; ya no hay pantalla para cambiarlos.

### 30 dic 2026, 21:12 · Claude Code
- **La parte de los clippers está cerrada** (Mustapha: «quita la parte de clippers en la web y que empiece con un título de ClipProfit Team con un login y directo al panel»). La web empieza en «ClipProfit Team» con «Entrar con Google» y de ahí al panel. Los enlaces antiguos (campañas, mis clips, ranking, soporte, formación, retiros…) llevan a la entrada; «Lanzar una campaña», a clipprofit.es.
- **Solo entran los administradores y las personas de «Equipo».** A nadie más se le crea cuenta; a los antiguos clippers se les cierra la sesión.
- Siguen igual los enlaces de los clientes (informe, calendario, visto bueno), las reservas, la landing, el conector de Claude y las páginas legales.
- **Panel técnico:** sale en el perfil del técnico en lugar de «Panel antiguo» (salud, errores, copias y notas), ya sin nada de clippers ni de Whop.
- Ajustes: «Redes conectadas» enseña solo las cuentas ya conectadas (las nuevas se conectan en la ficha del cliente, y «Reconectar» ya no pierde los permisos de contestar y publicar).
- Buscador del panel: solo clientes, también por el @ de una de sus cuentas.
- Términos, Privacidad, Cookies, Aviso legal y Eliminación de datos reescritos: herramienta de gestión de redes para creadores, con fecha 30 dic. Ya no hablan de clippers.
- **No se ha borrado ningún dato.** Lo antiguo sigue guardado y apagado; con `CLIPPERS=1` en las variables vuelve la web de antes. Borrar datos: solo con el sí de Mustapha.
- Los vídeos de campañas antiguas ya no se leen por la noche (menos gasto de Apify) ni se pregunta nada a Whop.
- Pendiente: Google y TikTok piden que la web de la app no sea solo una página de entrada. Decidir qué página pública se pone en sus consolas antes de mandar las revisiones.

### 30 dic 2026, 20:46 · Claude Code
- Sin cambios en la web. TikTok (mirado en su consola, solo leyendo): la app «Clipprofit Hispano» está **aprobada y activa desde el 23 dic 2026**, con Login Kit y los permisos `user.info.basic`, `user.info.profile`, `user.info.stats` y `video.list`. No tiene Content Posting API (publicar). La web ya usa las claves de Production; falta reconectar las cuentas.
- Para cambiarla: «Create Revision» (copia que se edita y se envía a revisión). La descripción y la explicación aprobadas hablan de clippers y de que nunca se publica nada: hay que cambiarlas. No se ha creado la copia.
- Para pedir publicar en TikTok faltan tres cosas en la web: que el cliente conecte su cuenta él mismo con un enlace (hoy se conecta desde el panel), que el visto bueno sea obligatorio en TikTok (hoy es opcional) y la pantalla de publicar que exigen sus normas (nombre de la cuenta, privacidad sin valor puesto, comentarios/dúos/pegar apagados, contenido comercial y aviso de música).

### 30 dic 2026, 20:35 · Claude Code
- Sin cambios en la web. Estado de las apps, mirado hoy en sus consolas (solo leyendo):
- Google (proyecto NexorClips, app «ClipProfit Hispano»): marca verificada; el acceso a los datos sigue en revisión (última revisión, 2 dic; va por «Requisitos de la política de privacidad»). Solo se pidió `youtube.readonly`, y la justificación enviada dice que es una plataforma de clippers y que nunca se sube nada. Para publicar hay que cambiar ese texto y pedir `youtube.force-ssl`. Lleva 7 de 100 usuarios.
- YouTube ya no deja en privado lo que se sube por la API sin auditoría (desde el 2 nov 2026). Corregido en CLAUDE.md.
- TikTok: estado sin comprobar, hace falta que Mustapha entre en TikTok for Developers. Sus normas no aceptan para publicar directo las herramientas que solo sirven para las cuentas que lleva uno mismo o su equipo.
- Mustapha quiere quitar del todo la parte de clippers: pendiente de su visto bueno al plan. Ojo: los vídeos de los clientes usan las mismas tablas (`Campaign`, `Submission`, `CampaignAccount`), no se pueden vaciar.

### 30 dic 2026, 19:38 · Claude Code
- La barra de la izquierda ya no se va hacia arriba al cambiar de sección (vídeo de Mustapha). Se guardaba la posición de la barra, pero desde el diseño nuevo lo que se desliza es la lista de dentro (`.adm-nav`). Ahora se guardan las dos, también al entrar en «Móviles» o al recargar, que cargan la página entera.
- Si se llega a una sección por otro enlace y en la barra quedaba escondida, la barra baja lo justo para que se vea marcada.

### 30 dic 2026, 18:55 · Claude Code
- «Mis chats» enseña los pantallazos que la IA va mirando en cada encargo (Mustapha: «en vez de grabar, simplemente poner la secuencia de pantallazos en mis chats», «privacidad máxima»). Son las mismas fotos que ya se le mandan a la IA, más pequeñas: no se graba nada ni se le pide nada nuevo al móvil. Al pulsar uno se ve en grande, con el paso, y se pasa con las flechas.
- Se cierran en el navegador con la misma contraseña que los chats. Tabla `movil_shot`; la web rechaza cualquier foto que no venga en su sobre. Solo de lo que habla el técnico con un móvil sin compartir. Un año, y al llegar a 500 MB se van los más viejos (lo escrito se queda). No van en la copia de seguridad diaria (`BACKUP_SKIP`), porque pesan.

### 30 dic 2026, 18:43 · Claude Code
- «Móviles» → «Mis chats», con contraseña (Mustapha: «quiero que sea imposible que lo vean los demás, que bajo ningún concepto ni por error les pueda aparecer»). Los chats se cierran en su navegador (AES-GCM, y la clave de cada uno con RSA-OAEP 3072) y a la web solo llegan sobres: `movil_web.py` rechaza cualquier otra cosa. Para abrirlos hace falta su contraseña, que no sale del navegador (PBKDF2-SHA512, 600.000 vueltas) ni se guarda en ningún sitio. Se pide cada vez, se olvida al cerrar la ventana y la ventana se cierra sola a los 5 minutos sin tocarla. A los 10 fallos, 15 minutos de espera.
- Tabla `movil_lock`: una sola fila (id = 1). Desde que se crea, «Mis chats» no existe para ninguna otra cuenta, aunque se ponga de técnico (404 y sin botón).
- Lo que ya había guardado antes de la contraseña se mete en sobres la primera vez que él abre (`_older`).
- Si la olvida, lo guardado no se puede recuperar. Para empezar de cero hay que borrar a mano su fila de `movil_lock` y las suyas de `movil_copy`, y solo si él lo pide: a propósito no hay botón.

### 30 dic 2026, 18:25 · Claude Code
- «Móviles» → «Mis chats»: la ventana se vuelve a abrir aunque el navegador, con la página en segundo plano, no avise de que se cerró.

### 30 dic 2026, 18:14 · Claude Code
- «Móviles»: fuera la nota «Sin créditos» de la barra de escribir (Mustapha: «quita lo de sin créditos»).
- «Móviles» → «Mis chats» (Mustapha: «no los guardes, que no lo pueda ver nadie del equipo, pero que se guarde una copia de seguridad mía que solo puedo ver yo de lo que se ha hablado con el agente»): con el móvil sin compartir, el chat se sigue yendo de la pantalla al desconectar, y aparte queda una copia de lo que habla el técnico. Tabla `movil_copy`, cifrada con `enc` (la clave `TOKEN_KEY`: si se cambia, las copias viejas ya no se pueden abrir), un año. Dirección `/admin/movil/copia` en `ONLY_TECH`, y siempre busca por la cuenta de quien entra. No sale en el chat del equipo, ni por el conector de Claude, ni en el registro de actividad. De los demás no se guarda copia de sus chats sin compartir. Sin fotos de la pantalla.
- Lo de los móviles compartidos no cambia: ese chat se guarda y lo ve el equipo. `/privacidad` lo explica.

### 30 dic 2026, 16:59 · Claude Code
- La sección «Móvil» se llama ahora **«Móviles»** (la dirección sigue siendo `/admin/movil`).
- **El chat de «Móviles» es igual que «Hablar con el agente»**: mismos globos, puntos de «escribiendo», respuesta palabra a palabra y barra de escribir. Los dos usan el mismo motor, `CPCharla`, en `static/social.js`: lo que se cambie ahí se ve en los dos. Los pasos se pliegan al acabar.
- **Pulsa lo que haga falta para cumplir la orden, sin preguntar** (Mustapha: «quiero que pulse lo que necesite pulsar para hacer la orden»). Solo pide el «Sí» antes de pagar, y si va a enviar, publicar, borrar, autorizar o abrir una web desconocida que nadie ha pedido. Cuentas, contraseñas y tarjetas siguen fuera, y el tope de «me gusta» también.
- **Privacidad** (Mustapha: «que de Claude se coja la IA», «cada cliente utiliza su propia IA y ninguno le puede preguntar a la IA del otro»). Cada uno usa solo su IA. Todas leen la conversación entera del móvil, sin decir quién escribió cada cosa. Los correos, las claves y las carpetas del PC se tapan antes de guardar (`_veil`, en `movil_equipo.py`).
- Lo que no se ve en el código de la web: Claude Code le pasa por su cuenta a la IA el correo de la sesión, y no hay ajuste para quitarlo. En el PC de Mustapha lo corta `privado.py` antes de salir. El Claude Code de otra persona del equipo no empieza en blanco: lleva su propia memoria; tiene orden de no contarla y la web tapa lo que se guarda.
- Prueba nueva: `test_movil_chat_keeps_nothing_private_from_anyones_claude`. Probado con móviles simulados en ordenador y en 320–768 px. Pendiente: un móvil de verdad con otra persona del equipo. «Abierto al equipo» sigue apagado.

### 30 dic 2026, 15:56 · Claude Code
- «Móvil»: como mucho 3 Claude esperan a la vez a un móvil (antes 5), para que la web no se quede sin sitio. En Railway la web arranca con un solo proceso de 8 huecos (`--workers 1`, puesto allí), no con los 2 del `Procfile`: tenerlo en cuenta en lo que espere.

### 30 dic 2026, 15:46 · Claude Code
- **«Móvil»: móviles compartidos con el equipo, y el chat de cada móvil guardado** (Mustapha: «que lo que escribe cada uno en el chat de un móvil se queda guardado y todo el equipo lo puede ver», «cada uno ejecutándolo desde su propio Claude Code»). Quien tiene un Android enchufado pulsa «Compartir con el equipo». Los demás le escriben desde su Claude Code, por el conector de siempre, y en «Móvil» se ve quién pidió qué, los pasos y la respuesta. No hay chat para hablar entre personas: lo descartó él.
- **Nace cerrado: hoy solo lo ve el técnico.** Se abre con «Abierto al equipo», arriba en «Móvil». Entonces entran los dueños y quien tenga «Móvil» marcado en Equipo. No lo he encendido: lo decide Mustapha.
- El conector tiene un nivel más, «Todo eso y manejar los móviles». Las conexiones que ya había no lo tienen: cada uno lo activa en «Claude» o con «Dar permiso» en «Móvil», y luego cierra y abre su Claude Code.
- Publicar, enviar, comprar, borrar y aceptar siguen pidiendo un «Sí», que se pulsa en la web y nunca desde Claude. Un encargo a la vez por móvil, y cualquiera puede pararlo.
- Se pueden conectar varios móviles en la misma página.
- La IA de pago y «Mi Claude» siguen siendo solo del técnico. Archivos: `movil_equipo.py` (nuevo), `movil_web.py`, `claude_mcp.py`, `static/movil.js` y `.css`. Tablas nuevas `movil_phone` y `movil_task`; lo hablado se borra al año. Privacidad, apartado 2.5, al día.
- Probado con dos personas y dos móviles simulados, y con un Claude Code de verdad sobre un móvil simulado. Pendiente: hacerlo con un móvil de verdad y con otra persona del equipo.

### 30 dic 2026, 14:44 · Claude Code
- **«Móvil»: el chat piensa con el Claude de Mustapha, sin gastar créditos** (Mustapha: «quiero conectarlo y manejarlo desde la web, como la versión que hicimos»). La página habla con «Mi Claude», un programa pequeño de su PC (`proyectos/control-moviles/puente.py`, fuera de este repositorio, puerto 8786) que abre su Claude Code. Al abrirlo, la página se conecta sola; el navegador pregunta una vez y se pulsa «Permitir».
- La IA de pago sigue ahí, apagada, dentro de «O usar la IA de pago».
- Los frenos son los mismos en las dos: están en la página. Ese Claude no tiene más manos que las del móvil, y el programa solo contesta a app.clipprofit.es.
- Solo en `/admin/movil` la CSP deja conectar con `ws://127.0.0.1:8786`; por eso esa página se carga entera (`turbo-visit-control`).
- Probado con el móvil simulado y con su Claude de verdad. Sigue pendiente un móvil de verdad.

### 30 dic 2026, 14:09 · Claude Code
- **«Móvil» (Sistema), solo para el técnico y de prueba.** Se enchufa un Android por USB al PC y se ve y se maneja desde la web, a mano o pidiéndoselo a una IA. No se instala nada en el PC: el navegador habla con el móvil por WebUSB (solo Chrome y Edge de ordenador, con «Depuración USB» encendida). Felipe y el equipo no la ven: les da 404 y no sale en su menú. Si `TECH_EMAILS` está vacío no la abre nadie.
- La IA nace apagada y tiene su propio tope (1 $ al día), aparte del de los agentes que contestan. Cada encargo gasta dinero de la clave de Claude. A Claude le llegan fotos de la pantalla del móvil; en ClipProfit no se guardan.
- Frenos en el código, no solo en las instrucciones: publicar, enviar, comprar, borrar y aceptar piden su sí; no crea cuentas ni escribe contraseñas o tarjetas; 3 «me gusta» o «seguir» por encargo como mucho.
- Archivos: `movil_web.py`, `static/movil.js`, `static/movil.css`, `static/movil/` (el programa de pantalla de scrcpy 3.3.1, licencia Apache 2.0). `social_ia.ask()` sale de `_call` para usarla también aquí.
- Probado con un móvil simulado por USB en Edge (cable, pantalla, toques, IA con respuestas falsas, 9 tamaños). Pendiente: probarlo con un móvil de verdad y con la IA de verdad. Darle acceso a Felipe, solo cuando Mustapha lo diga.

### 29 dic 2026, 23:46 · Claude Code
- Publicaciones: quitada la tarjeta «Por hacer a mano» (Mustapha: «elimínalo por completo, no sé qué es») y el número rojo del menú, que contaba lo mismo. No volver a ponerla.
- Lo que avisaba sigue en su sitio: lo que no ha salido se marca en rojo en el calendario y manda un correo, y los botones («Ya está fijado», «Reintentar comentario»…) están dentro de cada publicación.

### 29 dic 2026, 23:37 · Claude Code
- **Publicaciones, lo que se veía mal en un vídeo de Mustapha usándola.** Al volver atrás y pulsar una hora, la página se quedaba en blanco un instante, salía otra vez el calendario y luego la página nueva: la marca de la animación de entrada seguía puesta y empezaba de nuevo. Ahora se quita al salir (en todo el panel nuevo), al volver atrás no hay animación y Publicaciones no lleva ninguna.
- Mes, Semana, Lista, las flechas y «Nueva» (también desde una hora del calendario) salen en el acto: `static/instante.js` guarda su copia. De «Nueva» se guarda una por cliente y se le pone el día y la hora pulsados; si en `post.html` cambian los cuatro sitios donde van, hay una prueba que avisa. Las portadas se traen por detrás con la copia.
- La opción pulsada de una barra que se desliza ya no se ve gris. Mientras carga una portada se ve un gris claro, no naranjas y morados. La hora que sale bajo el ratón no deja rastro.
- Con «Filtros», «···» o un desplegable abierto, pulsar fuera solo lo cierra: antes abría «Nueva publicación» con la hora que hubiera debajo.
- «Lo próximo» dice las mismas horas en Lista que en Semana y Mes (en Lista ponía «Libre» en todos). La primera hora de la semana ya se lee y su ficha no va pegada a los días. Las horas del calendario ya no enseñan su dirección abajo a la izquierda, encima del menú.
- El segundo clic de un doble clic no cuenta si la página ya ha cambiado.

### 29 dic 2026, 22:40 · Claude Code
- Medido en la web real con todo puesto. Lo que tarda el servidor por página, antes → ahora: Resumen 333–524 → 52–76 ms, Clientes 307–616 → 26–45, Cuentas 331–1.563 → 28–66, Publicaciones 322–780 → 45–82, Mensajes 489–588 → 46–59, ficha de cliente 694–1.009 → 111–296. Una parte viene de hacer la mitad de preguntas y otra de que a esta subida le tocó una máquina más rápida, así que en otra subida puede salir algo peor.
- Al pulsar en el panel, con las copias en memoria: menú 36–108 ms (Ajustes 218) y ficha de cliente 96–99 ms, con un solo clic.

### 29 dic 2026, 22:35 · Claude Code
- `/favicon.ico` ya existe (sirve el icono de siempre, sin tocar la base de datos). Los navegadores lo piden solos: en un día falló 243 veces, y cada fallo hacía varias preguntas a la base de datos y se apuntaba en el registro de errores.
- La subida anterior (`7101f56`, la mitad de preguntas a la base de datos) se quedó más de 10 minutos en Railway sin llegar a arrancar el contenedor, sin ningún error en el registro. La web siguió en pie con la versión de antes. Esta subida la incluye.

### 29 dic 2026, 22:24 · Claude Code
- **Segunda parte de la auditoría de rendimiento: la mitad de viajes a la base de datos.** Al medir la web real salió que cada pregunta a la base de datos cuesta entre 1 y 13 ms aunque sea pequeña (la web y la base están en la misma región, pero en máquinas distintas: depende de la que asigne Railway en cada subida). En la copia local no se nota. Lo que manda es cuántas preguntas lleva cada página.
- La campanita está quitada del panel nuevo, pero se seguía calculando en cada página y cada 20 segundos en cada pestaña abierta: 9 preguntas para nada. Ya no. En la parte de clippers y en el panel antiguo sigue igual.
- Los ajustes se guardan en memoria y se tiran en cuanto alguien guarda uno; los archivos de diseño ya no miran quién los pide; una conexión recién usada no se comprueba otra vez.
- Preguntas por página, antes → ahora: Equipo 14 → 4, Resumen 23 → 13, ficha de cliente 32 → 15, Publicaciones 44 → 22, Mensajes 48 → 23, Ajustes 40 → 7, el aviso de cada 20 segundos 11 → 2. Las 23 páginas comprobadas salen idénticas a las de antes.

### 29 dic 2026, 22:06 · Claude Code
- **Auditoría de rendimiento del panel y todo al instante** (Mustapha: «hay botones que tengo que pulsar 2 veces o pulso y tengo que esperar… quiero todo al instante; somos 5 personas en el equipo»). Qué pasaba: la web atiende 8 cosas a la vez para todo el equipo; un calendario pedía 50 portadas de golpe y cada página de Mensajes abierta ocupaba un hueco de 4 a 7 segundos por minuto, así que los clics hacían cola. Y al pulsar un cliente no cambiaba nada en pantalla hasta que llegaba la página: parecía que no había funcionado, y pulsar otra vez la empezaba de nuevo.
- **Al pulsar, sale al momento** (`static/instante.js`, nuevo, solo en el panel nuevo): las secciones y pestañas se piden por detrás y se guardan en la memoria de la pestaña; al pulsar salen en unas centésimas y, si algo ha cambiado, se pone al día sin saltos. Al guardar cualquier cosa se tiran las copias. Pulsar dos veces ya no empieza de nuevo y lo pulsado se atenúa si hay que esperar.
- **Mensajes** lee las redes por detrás: ya no ocupa la web, y todos los que la tienen abierta ven a la vez lo nuevo y lo que contesta otro.
- **Botones que daban error a la primera:** una foto o un aviso que llegaba tarde podía dejar la sesión de antes, y el siguiente botón fallaba o se perdía el «Guardado». Ahora la sesión solo la escribe quien la cambia.
- **Menos trabajo por página:** los ajustes, las conexiones y las reservas se leen de una vez (Reservas: de 74 preguntas a la base de datos a 13; Nueva publicación: de 82 a 24); la ficha de un cliente ya no carga enteros todos sus vídeos; las cifras de cada cliente se preparan por detrás; las portadas se guardan un mes en el navegador.
- `Server-Timing` dice ahora cuánto tarda la base de datos en cada página y cuántas preguntas lleva. No se ha cambiado nada en Railway (sigue con 1 proceso y 8 hilos).

### 29 dic 2026, 21:34 · Claude Code
- **Publicaciones se abre en la semana de hoy** (Mustapha: «pon predefinido semana»). Mes y Lista siguen al lado. Al programar, se abre la semana donde ha quedado. Un enlace con «?mes=» abre ese mes; de una semana de otro mes se pasa a ese mes.
- **Sin animación propia al entrar** (Mustapha: «solo la tiene esa sección»): entra como las demás. Solo se desliza al pasar de un mes o de una semana a otra. También en el calendario que ve el cliente.
- **Calendario | Ideas sin la caja blanca** que se colaba detrás del texto: solo la raya azul.
- **Mes | Semana | Lista se distingue del fondo**: mismo gris, esquinas y letra que Comentarios | Privados. En el móvil, también las columnas de Ideas. «Lista» vuelve a salir en el móvil (la escondía un estilo del calendario de antes).
- Archivos: `social_plan.py`, `social_posts.py`, `templates/admin/posts.html`, `static/planificar.css`, `static/panel-pro.css`, `static/style.css`.

### 29 dic 2026, 21:13 · Claude Code
- **Anuncios en Claude** (idea 15, Mustapha: «ejecuta eso»): se le puede preguntar «¿cuánto me cuesta cada reserva y qué anuncio paro?». Compara cada anuncio con los demás y con los días de antes, y avisa cuando aún hay pocos datos. Solo mira: parar un anuncio se hace en Meta.
- **Qué vídeo trae clientes** (idea 9): tarjeta nueva en la ficha de cada cliente. Se crea un código, se pega en su web y dice cuánta gente llega desde cada vídeo y cuánta reserva, rellena un formulario, escribe por WhatsApp, llama o manda un correo. De la bio se sabe la cuenta, no el vídeo, y así se dice. También se le puede preguntar a Claude. **Nace apagado:** ningún cliente lo tiene puesto. El «enlace que se puede medir» de una publicación lleva ahora una marca suya para saber de cuál viene.
- **Claude para tus clientes** (idea 17): botón «Claude del cliente» en la ficha. Crea un código de un solo uso y el mensaje listo para mandar; con eso el cliente conecta su Claude, pregunta «¿cómo voy este mes?» y, si quiere, aprueba sus publicaciones o pide cambios. Solo ve lo suyo y solo lo que ya se le enseña. **Nace apagado:** no hay ningún código creado.
- Privacidad: apartado 2.6 nuevo (webs de clientes) y el 2.5 cuenta la conexión del cliente. El cliente que ponga el código tiene que nombrarlo en su propia política de privacidad.
- **Pendiente:** ninguna de las dos conexiones se ha probado todavía desde un Claude de verdad, solo con uno simulado; el código de la web, solo en una web de mentira.
- Archivos: `web_cliente.py`, `claude_cliente.py`, `static/cp-web.js`, `templates/admin/_web_cliente.html`, `templates/admin/_claude_cliente.html` (nuevos), `claude_mcp.py`, `social_posts.py` (`client_says`), `app.py` (`WebVisit`, `ClaudeCode`, columnas `web_*` y `claude_link.campaign_id`), `static/planificar.js`, `templates/legal_privacy.html`.

### 29 dic 2026, 22:06 · Claude Code
- **Calendario de Publicaciones:** las portadas del mes son mucho más pequeñas, centradas y sin tapar el número (Mustapha: «se ven demasiado grandes, que se ve feo»). La casilla es un poco más baja. Las que no tienen imagen llevan el dibujo de lo que son.
- **Quitadas «Automáticas» y «Perfil»** (Mustapha: «elimina eso», «quita Perfil»), con su motor y sus pantallas. No había ninguna lista creada. En la base de datos quedan la tabla `social_list` y las columnas `list_id` y `pos`, vacías y sin usar.
- **La pastilla blanca se desliza en todo el panel** (Mustapha: «todo de este tipo que se deslice»): Mes | Semana | Lista, Instagram | Facebook encima del móvil, En público | Por privado, y la raya de Calendario | Ideas. Las que ya lo hacían siguen igual.
- **Desplegables:** hueco entre una opción y otra, para que la elegida y la que señalas no se junten. En Mensajes, «Lo que escriben» va centrado.
- Archivos: `static/planificar.css`, `static/planificar.js`, `static/app.js` (`GRUPOS`), `static/panel-pro.css`, `social_plan.py`, `social_posts.py`, `app.py`.

### 29 dic 2026, 19:24 · Claude Code
- **«Nueva publicación» rehecha con el diseño «Estudio»** (Mustapha: «esto es muy cutre, no se ve nada premium» → cuatro diseños → «hagamos el 1»). A la izquierda se escribe, a la derecha un móvil enseña cómo queda en cada red, y abajo una barra con el día, la hora, repetir, el visto bueno y «Programar». Es la misma pantalla para editar una ya hecha y para las piezas de las listas automáticas.
- **Cuentas:** salen como fichas con su foto y su red. «Añadir» abre una ventana con una fila por marca y sus redes al lado; si una no se puede usar, dice por qué. «Marcar todas» y «Quitar todas».
- **Día y hora:** al pulsar la fecha sale la semana, con un punto en los días que ya tienen algo, y las mejores horas de ese cliente. Si la hora elegida es una de ellas, lo dice al lado.
- **Texto:** hashtags, menciones y enlaces en azul mientras se escribe, contador con el límite de la red más corta, y pestañas cuando cada red lleva el suyo. Lo demás (primer comentario, canción, más opciones, portada) va en ventanas y la fila enseña lo que hay puesto.
- **No se ha perdido ninguna función** ni ha cambiado lo que se guarda: mismos campos, mismas comprobaciones. «Publicar ya» sigue preguntando antes. Intro en un campo ya no envía el formulario sin querer.
- Sin cuentas elegidas solo enseña las opciones de las redes que ese cliente tiene listas (en Fixcal salía «Título para YouTube» con YouTube apagado).
- Arreglado de paso: irse de la pantalla con una subida a medias daba un error por detrás.
- Archivos: `static/publicar.css` (nuevo, clases `np-`), `templates/admin/_estudio.html` (nuevo), `templates/admin/post.html`, `static/publicar.js`, `static/planificar.js`, `social_posts.py` (`brands`, `busy_days`, `day_text`). «Varias a la vez», las listas y el calendario no cambian de aspecto.
- Comprobado en la copia local: 15 recorridos enteros (guardar, reabrir, programar, editar, carrusel, portada, texto por red, IA…), 14 pantallas en 22 anchos de 320 a 2560 px y 408 pruebas. **Sin comprobar:** una publicación real en las redes con esta pantalla.

### 29 dic 2026, 17:56 · Claude Code
- **Acabado fino del panel, con botón para quitarlo** (Mustapha: «perfecciona lo que ya existe… con la opción de volver atrás si no me gusta»; «olvida la sección de clippers, solo el panel»). Sin tocar colores, letra ni sitio de nada: botones que responden al pulsar, desplegables que caen desde su botón, ventanas que entran y salen con su fondo, avisos con marca, fotos que tardan aparecen con fundido.
- **Volver atrás de verdad**: «← Clientes» y las flechas de volver, si la página de antes es esa, vuelven a ella con sus filtros y a la misma altura (mira el historial real del navegador; si no se sabe, el enlace hace lo de siempre). Atrás y adelante no repiten la animación de página nueva. Escape cierra también el menú de la cuenta.
- **Interruptor**: Ajustes → «Acabado nuevo» → Quitarlo / Ponerlo (ajuste `pulido`). Va en `static/pulido.css`, `static/pulido.js` y `templates/_pulido.html`; quitado, no se carga nada. No sale en clippers, páginas públicas ni panel antiguo (`pulido_aqui()`).
- Publicaciones, vista Lista en el móvil: las redes de cada vídeo ensanchaban la página; ahora pasan a la línea de abajo.

### 29 dic 2026, 17:31 · Claude Code
- **Claude: fuera la tarjeta «Pídele»** con las frases de ejemplo (Mustapha: «quita esto»). La de conectar ocupa todo el ancho, con los tres pasos al lado.

### 29 dic 2026, 17:24 · Claude Code
- **Conector con Claude** (Mustapha: «quiero que crees un conector con Claude»; es lo que pidió Felipe: darle órdenes al panel hablando con Claude). Pantalla nueva «Claude», en «Sistema». Se copia la dirección `https://app.clipprofit.es/mcp`, se pega en Claude (Conectores → «+» → Añadir conector personalizado) y se pulsa «Permitir». Sin claves. Vale en la web, el móvil y el ordenador, y en Claude Code.
- **Al permitirlo se elige qué podrá hacer:** «Solo mirar», «Mirar y preparar» (la marcada) o «Mirar, preparar y programar». Se cambia o se quita después en la pantalla.
- **Mirar:** clientes y sus cifras, cuentas, vídeos, calendario, ideas, mejores horas, pendientes, reservas y visitas de la web. **Preparar:** ideas, notas y borradores, con vídeo por enlace (Drive, Dropbox o cualquier https) o subido desde la terminal. **Programar:** poner en hora, cambiar la hora y quitarla.
- **Lo que nunca puede:** publicar al momento, borrar, encender agentes o listas, cambiar ajustes, leer privados, ni ver correos, teléfonos o apellidos de las reservas.
- Cada persona conecta el suyo y puede lo mismo que ella en el panel. En Equipo hay una sección nueva, «Claude», apagada para todos los que no son administradores. Lo que hace queda en la actividad y en «Lo último que ha hecho».
- Código en `claude_mcp.py`, tabla `claude_link` (solo huellas de los permisos). Política de privacidad: apartados 2.5 y 4.1.
- Comprobado: 6 pruebas nuevas y la conexión completa con el programa oficial de conectores, en local, con las dos versiones del protocolo. **Sin comprobar:** conectarlo desde una cuenta de Claude de verdad (tiene que pulsar «Permitir» la persona).

### 29 dic 2026, 17:07 · Claude Code
- Publicaciones con muchos vídeos al día (Fixcal sube 20 o 40): en el mes salen tres portadas por casilla y ya no se montan sobre el día de al lado; en la semana, lo publicado por fuera se junta por horas en una ficha («8 vídeos»); en la lista salen los cinco con más visitas y un botón para ver el resto del día (la página pesaba 1,8 MB con todos los clientes).
- La hora naranja de hoy ya no sale si esa hora ha pasado.

### 29 dic 2026, 16:55 · Claude Code
- **Publicaciones, nuevo de arriba abajo** (pedido por Mustapha: el calendario le parecía muy recto y muy estático, y quería lo de Metricool). El mes es una pared de portadas que se abren en abanico; arriba, lo próximo con cuenta atrás y los siete días que vienen; la semana va por horas y pinta en naranja las que mejor le van a ese cliente. Se arrastra entre días y entre horas.
- **Lo ya publicado fuera del panel también sale en el calendario**, con sus visitas. No gasta nada: son los vídeos que la web ya lee.
- **Nuevo:** ideas en tres columnas, listas automáticas (sacan sus piezas solas los días y horas que se digan, con o sin vuelta a empezar), cómo quedará el perfil (y cambiar dos de sitio), notas del equipo, etiquetas de colores, fechas señaladas, cambiar varias a la vez (día, etiqueta, copiar a otro cliente, a una lista, borrar), descargar para Excel y un calendario por enlace para el cliente.
- **Al crear una publicación:** los hashtags que mejor le van, emojis, enlace medido, canción de Instagram, no avisar a los suscriptores de YouTube, etiquetas y notas. En «Varias a la vez» se puede rellenar todo con un Excel.
- **Las listas automáticas nacen apagadas.** No se ha encendido ninguna ni se ha publicado nada.
- **Lo de Metricool que no se ha metido:** anuncios, bandeja de mensajes y página de enlaces (la web ya tiene los suyos), las redes que no están conectadas (X, LinkedIn, Pinterest, Threads, Google), música de TikTok (su API no deja) y traer archivos de Canva o Drive.
- Sin comprobar de verdad: publicar con una canción de Instagram (la API lo admite, falta una publicación real).
- 10 pruebas nuevas. `social_plan.py` es nuevo; la pantalla del calendario ha salido de `social_posts.py`.

### 29 dic 2026, 15:55 · Claude Code
- **Publicar encendido en Instagram y Facebook** (Mustapha dijo que sí): marcadas en Ajustes → «Publicar desde el panel». TikTok y YouTube siguen apagados.
- **Cuentas de Fixcal Asesores reconectadas** con Adrian Mollina: los 4 Instagram y las 4 páginas de Facebook ya tienen el permiso de publicar. No se ha publicado nada: falta una publicación de prueba con el sí de Mustapha.
- **Nueva publicación:** la primera vez se marcaba sola una cuenta por red, y en Fixcal eran de marcas distintas. Ahora, si hay varias cuentas en una red, no se marca ninguna; con una sola, sí. Desde la segunda salen las de la última publicación. Con prueba.

### 29 dic 2026, 15:40 · Claude Code
- **App de Meta «ClipProfit Hispano» en vivo** (Mustapha dijo que sí). Añadidos los permisos `instagram_content_publish` y `pages_manage_posts`, y la app ha pasado de «En desarrollo» a «Publicada». No ha hecho falta revisión ni verificar el negocio. Se puede volver atrás en Meta → Publicar → «Anular publicación».
- Sigue valiendo solo para cuentas que lleva alguien con rol en la app (Adrian Mollina).
- Falta: encender «Publicar desde el panel» en Ajustes, volver a conectar las cuentas aceptando los permisos nuevos y hacer una publicación de prueba. En la web no ha cambiado nada: publicar sigue apagado.

### 29 dic 2026, 15:20 · Claude Code
- **Publicaciones: programar en las redes desde el panel** (Mustapha: «lo de programar publicaciones con todas las funciones posibles»; Felipe: «un Metricool propio»). En el menú, «Publicaciones». **Publicado pero apagado: no sale nada** hasta encenderlo en Ajustes → «Publicar desde el panel» y volver a conectar las cuentas aceptando el permiso.
- **Calendario** por mes, semana o lista, por cliente, red y estado; se arrastra una publicación a otro día. Arriba, lo que hay que hacer a mano (lo que no ha salido, terminar en TikTok, fijar el comentario, cambios que pide el cliente).
- **Nueva publicación:** vídeo, foto, carrusel, historia o texto, en Instagram, Facebook, YouTube y TikTok a la vez. Portada (un momento del vídeo o una imagen), un texto distinto en cada red, primer comentario automático, etiquetas, colaboradores, reel de prueba, encuesta, textos guardados, escribir con IA, mejores horas de ese cliente, repetir y vista previa.
- **Varias a la vez:** se suben hasta 60 archivos y se reparten solos por los días y horas que se elijan.
- **Visto bueno del cliente:** un enlace privado con «Me gusta» o «Pedir cambios». Sin su sí no se publica.
- Si algo falla se reintenta tres veces y avisa por correo; nunca publica dos veces lo mismo. Los archivos se borran de Bunny a los 7 días.
- Límites que ponen las redes: TikTok deja el vídeo en los borradores de la app; YouTube lo deja en privado hasta que Google revise la app; fijar un comentario es a mano; en Facebook, con la app de Meta en desarrollo, lo publicado solo lo ve quien tiene un rol en ella.
- Datos: tablas nuevas `social_post`, `social_target`, `social_file` y `social_text` (se crean solas). Privacidad: apartado 2.5 nuevo. Permisos que hay que añadir a la app de Meta: `instagram_content_publish` y `pages_manage_posts`.
- Sin comprobar: publicar de verdad en ninguna red (solo con redes simuladas).
- 15:35 · Retoque en pantallas medianas (de 900 a 1180 de ancho): el tipo de publicación y «Guardar borrador» ya no se cortan.

### 29 dic 2026, 15:05 · Claude Code
- **Hablar con el agente: se ve con qué modelo funciona y se puede cambiar** (Mustapha: «en el agente pon el modelo que tiene y que se pueda cambiar»). Debajo de donde se escribe hay un desplegable: Opus 5.6, Sonnet 5.6 o Haiku 5.5, con lo que cuesta cada respuesta. Se guarda al elegirlo, solo para ese cliente, y con ese contesta, aprende y habla.
- Quien no elige nada usa el de Ajustes (Opus 5.6). En Ajustes ahora también salen los nombres de los modelos.
- Datos: columna nueva `AutoAgent.ai_model` (vacía = el de Ajustes; se crea sola). El tope de gasto al día sigue siendo uno para todos.

### 29 dic 2026, 14:50 · Claude Code
- **Todos los desplegables del panel, como el de «Últimos 30 días»** (Mustapha: «cambia todas las barras de este tipo, no me gustan»). Fuera el borde azul al abrir y la opción en azul y negrita: ahora las opciones van en gris y la elegida en negro sobre gris con el ✓. Son los de cliente (Mensajes, «Hablar con el agente» y Cuentas), Ajustes, Tráfico, Avisos, las ventanas y los menús de pestañas del móvil. Los de cliente llevan icono, como el del calendario.
- De paso: en Avisos (móvil) ya no se corta el texto de los filtros, y el menú de clientes de Cuentas queda alineado con su botón en el móvil.

### 29 dic 2026, 14:20 · Claude Code
- **El agente ya no busca nada del cliente por su cuenta** (Mustapha: «quita lo de información que has buscado del cliente, eso a ti no te importa hasta que te lo digan»). Nace en blanco: solo sabe lo que se le cuenta en el chat, y su web y sus vídeos los lee solo si se le pide ahí. Sin eso, no gasta IA.
- Quitados los botones «¿Qué sabes del cliente?» y «¿Qué te falta saber?».
- Lo que ya habían encontrado solos se quita una vez (`forget_found`); lo que les dijo el equipo se queda. Queda una copia en el ajuste `agentes_encontrado`.

### 29 dic 2026, 13:50 · Claude Code
- **Primer mensaje del agente, largo pero general** (Mustapha: «no tan explícito», «largo pero no diciendo cosas muy precisas»): saluda con el nombre del cliente, dice de qué se encarga y que aún no tiene instrucciones, y pide que le cuenten cómo quieren que trabaje. Sin lista ni ejemplos.

### 29 dic 2026, 13:35 · Claude Code
- **Hablar con el agente: primer mensaje mejor** (Mustapha). Saluda con el nombre del cliente y pide tres cosas con ejemplos: qué quieres conseguir, cómo habla y qué no puede decir. Es el texto `HELLO` de `social_agent.py`; sale solo mientras no tiene instrucciones.
- En el chat, un mensaje del agente que no cabe entero (móviles pequeños) se ve desde el principio, no desde el final.

### 29 dic 2026, 13:20 · Claude Code
- **Borrado lo hablado con el agente de Fixcal Asesores** (Mustapha lo pidió y lo confirmó). Se hace una sola vez al arrancar (`forget_agent_chat`): solo ese chat. Lo que sabe el agente, los mensajes de la gente y lo que se hable después no se tocan.

### 29 dic 2026, 13:05 · Claude Code
- **Mensajes: fuera el botón negro «Contestar» y «Sin contestar» de cada fila** (Mustapha). Al lado de cada persona queda la frase con el porqué (le faltan las instrucciones, la IA está apagada, escribió antes de encenderla…), y toda la columna va centrada, también en móvil.
- «Contestar» se queda solo en las tarjetas de «Te necesitan», porque es el único sitio desde donde atender a quien la IA pasa al equipo. Si el envío falla, esa persona ya no desaparece de ahí.
- **Sin la bolita azul en las casillas de escribir del panel.** La pone Microsoft Edge (su ayuda para escribir), no la web; se le pide que no salga con `writingsuggestions="false"` en `base.html`.

### 29 dic 2026, 12:48 · Claude Code
- **Fotos de quien comenta en Instagram, con yt-dlp** (Mustapha: «con yt-dlp mejor»). Gratis y sin entrar con ninguna cuenta: se abre el vídeo público una vez y salen las fotos de todos los que se ven comentando. Quien no se ha puesto foto sigue con su letra.
- Lo que no salga ahí se pide por la vía oficial, como antes. Facebook y los privados no cambian.
- No es la vía oficial de Instagram: si algún día corta el paso al servidor, se para 6 horas y se quedan las letras. Leer y contestar mensajes va aparte y no se entera.
- Hace falta yt-dlp del 12 de diciembre o más nuevo (`requirements.txt`). Privacidad: puesto de dónde sale la foto.

### 29 dic 2026, 12:40 · Claude Code
- **«Hablar con el agente», los márgenes** (Mustapha, sobre una captura): la flecha de volver va pegada al título, sin la línea «← Mensajes» encima, y así sobra menos hueco arriba.
- El chat ocupa todo el ancho de la tarjeta: el agente pegado a la izquierda, lo tuyo pegado a la derecha y la casilla de escribir de lado a lado.
- Fuera la barra de desplazamiento. Se sigue subiendo con la rueda o con el dedo.

### 29 dic 2026, 12:38 · Claude Code
- **«Mensajes», diseño 4** (lo eligió Mustapha entre cuatro, «pero sin lo de contestar a mano»): lo que falta por contestar va en una sola línea, con la marca «IA» vacía, «Sin contestar» y el botón negro «Contestar» a la derecha. Igual en el móvil.
- Se quita «Escribir a mano». Al pulsar «Contestar» salen los puntos de escribiendo y luego el texto de la IA, que se lee, se retoca si hace falta y se manda. Nada sale solo.
- Si la IA no puede escribirlo, el motivo sale en la misma línea.

### 29 dic 2026, 12:33 · Claude Code
- **Fotos de quien escribe por privado en Facebook**: se piden como manda Messenger; de la otra manera no las daba. Si no salen, se vuelve a probar cada día.
- Visto con Fixcal: de quien comenta en Instagram casi nadie tiene cuenta profesional, así que la API oficial da muy pocas fotos. Y en Facebook, a muchos la red ni les pone nombre.

### 29 dic 2026, 12:30 · Claude Code
- **Fotos de perfil en «Mensajes»** (Mustapha): en vez de la letra sale la foto de quien escribe, con el logo de la red. Se piden solas al leer los mensajes, con las APIs oficiales y sin coste.
- Las hay de quien ha escrito por privado, de quien comenta en Facebook si la red dice quién es y de quien comenta en Instagram con cuenta profesional. De una cuenta personal que solo comenta, Instagram no la da: se queda la letra.
- Se guarda una copia pequeña porque los enlaces caducan, y se borra con los mensajes a los 90 días. Añadido a la política de privacidad.
- Si la red se queja, se dejan de pedir fotos un rato. No se para nada más.

### 29 dic 2026, 12:21 · Claude Code
- **El chat del agente, más premium** (Mustapha): al enviar, tu mensaje sube desde donde escribes; el agente enseña los tres puntos de «escribiendo» y contesta palabra a palabra; lo que cambia sale con su ✓. Tiene su cara, una esfera que gira y late mientras piensa. Si tarda, lo dice.
- Los mensajes van en una columna centrada y pegados a donde se escribe. El botón de enviar se enciende al escribir. En el móvil no se va el teclado al enviar.
- «Deshacer» ya no recarga la página. Tocando el chat, la respuesta sale entera de golpe. Con las animaciones quitadas en el aparato, sale todo sin ellas.
- Ya no se enseña la respuesta vieja que hablaba del botón «Encender» (ese botón ya no está ahí).

### 29 dic 2026, 12:04 · Claude Code
- **La IA se queda sin instrucciones y sin ellas no contesta a nadie** (Mustapha). Solo se le dan en «Hablar con el agente». Hasta entonces no se puede encender, «Contestar con IA» lo avisa sin gastar y «¿qué dirías si…?» también. Escribir a mano sigue funcionando.
- Quitado el encargo que se le había escrito en la entrada de abajo (conversar y mandar a la web): eso lo dirá quien ponga las instrucciones.
- Si se le quitan todas las instrucciones estando encendida, se apaga sola y lo dice en el chat. «Deshacer» la deja como estaba.
- En el chat caben unas instrucciones largas pegadas de una vez (hasta 8.000 letras y 60 instrucciones).
- «Hablar con el agente», en «Mensajes», es ahora un botón y no un enlace subrayado (Mustapha: «se ve feo»).
- No probado con la IA de verdad. **Sigue todo apagado** y no se ha enviado nada a nadie.

### 29 dic 2026, 11:38 · Claude Code
- **Los números de arriba en «Mensajes» dicen para qué está la IA** (Mustapha: «redirigir a la página web» e «interactuar con la audiencia»): personas contestadas, con enlace a la web y han entrado en la web, de los últimos 30 días. Cada persona cuenta una vez. Antes: contestados hoy, interesados hoy y te necesitan.
- A quién le hace falta una persona sigue saliendo en «Te necesitan» y con el número rojo de la barra. Con la IA apagada sigue saliendo cuántos hay sin contestar.
- La IA tiene ese encargo por escrito: conversar con quien comenta sin venderle nada, y mandar el enlace de la web por privado a quien le interese. En los comentarios públicos sigue sin poner enlaces. No probado todavía con la IA de verdad.
- **Sigue todo apagado.** No se ha enviado nada a nadie.

### 29 dic 2026, 02:51 · Claude Code
- **«Hablar con el agente» es solo el chat**, a toda la altura de la pantalla (Mustapha: «yo pondría solo el chat y ya, quita examen y todo»).
- **Fuera el examen**, también por dentro: ni se hace solo ni se puede pedir. Para encender la IA basta con que haya una cuenta conectada y sepa algo del cliente.
- **Aprende sin contarlo.** Ya no escribe «He leído… me quedo con… me falta saber…», y los que había no se enseñan. Lo aprendido no se ha borrado: es lo que usa para contestar. Se ve o se cambia preguntándole. Solo escribe si no encuentra nada que leer o si se le pide que lea otra vez.
- Desaparecen de esa página los resultados por días, lo último que ha hecho, la tabla de vídeos, «Lo que sabe», el botón «Reservó» y el código para contar reservas en la web de un cliente. Lo que ha hecho está en «Mensajes»; lo demás se le pregunta en el chat. «Reservó» a mano ya no existe.
- Los problemas (una cuenta en pausa, un fallo al aprender) salen ahora en «Mensajes», solo si los hay. Mientras vuelve a leer, sigue contestando y se puede parar.
- **Sigue todo apagado.** No se ha enviado nada a nadie.

### 29 dic 2026, 02:29 · Claude Code
- **«Mensajes», con el diseño que eligió Mustapha (el 1, «Pregunta y respuesta»).** A la izquierda lo que escribe cada persona y al lado lo que contesta la IA. Se contesta en la misma fila, sin abrir nada.
- Una **barra Comentarios | Privados** cambia la página entera al momento. Mustapha: «cambiando con una barra, no agregando más». Los filtros «Todos / Sin contestar» y el de cuentas desaparecen. A la derecha queda la red: Todo, Instagram o Facebook.
- Arriba, si la IA está contestando, con su interruptor y los números de hoy. Encender pregunta siempre antes; si le falta algo, el interruptor no se deja pulsar y se dice qué. **Sigue todo apagado.**
- «Te necesitan»: a quien la IA no ha sabido contestar sale lo primero, con el motivo. El número rojo sale también en su lado de la barra.
- Enviar y «Ya está» no recargan la página, y lo que se estaba escribiendo a otra persona no se pierde.
- Arreglado: con dos pestañas abiertas a la vez y un caso nuevo de la IA, «Mensajes» podía dar error 500.

### 29 dic 2026, 01:40 · Claude Code
- «Respuestas» ahora es **«Mensajes»**: una bandeja con todos los comentarios y privados de las cuentas de cada cliente, separada por Instagram y Facebook. A la izquierda quién ha escrito (Todos, Sin contestar, Comentarios, Privados y por cuenta); a la derecha la conversación entera. En el móvil, primero la lista y al tocar se abre la conversación.
- Contesta la IA. Si está apagada, se dice arriba con el botón para encenderla. En un mensaje suelto, «Contestar con IA» deja el texto y avisa de lo que no sabe; sale al pulsar «Enviar». Cada borrador cuesta alrededor de 1 céntimo y cuenta en el tope diario. «Escribir a mano» está al lado, en pequeño, para cuando haga falta (Mustapha: «posiblemente nunca se use»).
- En la lista se ve qué ha contestado la IA. Los números rojos son solo de las personas que ella no ha sabido contestar.
- El agente que contesta solo pasa a su propia página, con el botón «Agente IA» de arriba. A quien no sabe contestar lo pone el primero de la bandeja con «Te necesita». Sigue todo apagado.
- Los mensajes se leen solos cada 10 minutos, y cada minuto con la página abierta (gratis, por la API oficial). Se guardan 90 días. Tabla nueva `social_talk`; `campaign_account` gana `msgs_at` y `msgs_err`.
- En la página del agente, «Encendido, contestará solo» parecía decir que ya lo estaba: ahora dice «Cuando lo enciendas, contestará solo en 8 cuentas».
- Si una red falla, lo escrito no se pierde y se dice por qué al lado del recuadro. Lo que la red no permite (un privado de más de 24 horas) se explica en vez de fallar.
- Desaparecen «Contestar a mano» (`/admin/respuestas/ultimos`) y las tarjetas de «Necesita que lo mires». Política de privacidad (2.4) al día.

### 29 dic 2026, 00:55 · Claude Code
- **Respuestas: cada cliente tiene ya su agente, sin crearlo.** Mustapha: «que el agente esté creado automáticamente para cada cliente, por ahora solo Instagram y Facebook». Fuera el botón «Crear agente», el campo de la web y «Borrar el agente».
- En cuanto un cliente tiene una cuenta de Instagram o Facebook con permiso para contestar, su agente aprende y se examina solo, una vez. Sin cuentas no gasta nada: queda esperando. **Sigue naciendo apagado: encenderlo es cosa de una persona, con el botón.**
- La web la busca solo: la de sus enlaces o la que ponen en su perfil de Instagram o Facebook. Si no la encuentra, la pide en el chat.
- YouTube queda fuera por ahora: ni contesta ni se pide su permiso en Ajustes.
- Coste: unos 25 céntimos de IA por cliente, una sola vez. Como mucho lo intenta tres veces, y cuenta para el tope de 1 $ al día.
- Por dentro: `wake`, `ensure`, `pending` y `profiles` en `social_agent.py`, `profile` en `social_api.py`, `learned_at` y `tries` en `auto_agent`; fuera `/admin/respuestas/crear`.
- Comprobado: batería entera en verde (355) y la pantalla de 320 a 1440 de ancho, con datos de ejemplo.
- Visto en la web de verdad: el agente de Fixcal Asesores se ha creado, ha encontrado su web y se ha examinado solo con comentarios reales (0,27 $). El de Ventanas Cora espera a que se conecten sus cuentas, sin gastar.
- Arreglado al ver ese examen: al pasar a alguien al equipo decía «te he escrito por privado» sin haberlo hecho. Ahora no puede decirlo si no es verdad.
- Pendiente: encenderlos, cuando Mustapha haya visto su examen.

### 29 dic 2026, 00:20 · Claude Code
- **Respuestas pasa a ser un agente por cliente.** Mustapha: «es muy poco intuitivo… la idea es que sea un agente que trabaje solo, totalmente solo, que requiera hablarle si es necesario cambiar una cosa». Desaparecen los formularios, los tipos de respuesta y las palabras clave.
- Cómo va: se pone la web del cliente y se pulsa «Crear agente». Lee la web y los textos de sus vídeos, saca lo que tiene que saber y se examina con comentarios recientes de verdad, sin mandar nada. Se le corrige hablándole y se enciende con el botón. A partir de ahí contesta solo comentarios y privados en todas las cuentas del cliente.
- Hablándole se le cambia cualquier cosa (datos, órdenes, enlaces, tono, horas, ritmo, parar hasta un día), con «Deshacer», y también se le pregunta («¿Qué vídeo trae más clientes?»). Encenderlo la primera vez solo se puede con el botón.
- Lo que no hace solo: quejas, cobros, temas legales y lo que no sabe. Dice que el equipo le escribe, avisa por correo y sale en «Necesita que lo mires».
- Por dentro: `social_agent.py` (nuevo), `social_auto.py` y `social_ia.py` rehechos, tablas `auto_agent` y `agent_msg`, y `agent_id` en `auto_event`. Las dos respuestas «PRUEBA…» de Fixcal quedan sin uso en `auto_rule`; nunca estuvieron encendidas. «Contestar a mano» sigue igual. Privacidad 2.4 al día.
- Arreglado de paso: el desplegable de cliente ya no sale repetido junto a sus botones.
- Comprobado: batería entera en verde (354) y la pantalla de 320 a 1440 de ancho, con datos de ejemplo.
- Pendiente: probarlo con la IA de verdad en un cliente. Sin probar aún: Instagram, gente de fuera de la app de Meta, el privado a quien solo ha comentado y YouTube. **No hay ningún agente creado ni encendido.** Crear uno cuesta unos 25 céntimos de IA; no encenderlo sin que Mustapha lo diga.

### 28 dic 2026, 23:15 · Claude Code
- **Primera prueba de verdad de las respuestas, en la página de Facebook Fixcal World** (Mustapha dio el sí a los textos). El perfil Adrian Mollina comentó y escribió por privado; el panel lo recibió al momento y contestó por la API al privado y al comentario. Comprobado en Facebook: llegaron los dos.
- Falta probar: Instagram, escribir por privado a quien solo ha comentado, y todo ello con alguien de fuera de la app de Meta (Adrian Mollina está dentro).
- En el panel hay dos respuestas automáticas «PRUEBA…» de Fixcal World, **apagadas**. No encenderlas sin que Mustapha lo diga.
- Pendiente: en Edge, el desplegable de cliente de Respuestas sale repetido junto a sus botones.

### 28 dic 2026, 21:50 · Claude Code
- **Respuestas: pantalla «Contestar a mano».** Enseña lo último que han escrito en cada cuenta de un cliente (comentarios y privados) y deja contestar a una persona, en público o por privado, con el texto que escriba el equipo. Pide confirmación antes de mandar y no deja contestar dos veces a lo mismo.
- Lo pidió Mustapha para la primera prueba de verdad: «dime qué mensaje es y qué mensaje le vas a enviar, yo te lo apruebo».
- La clave `ANTHROPIC_API_KEY` ya está en Railway y la IA contesta: una prueba con datos inventados desde «Pruébala», 1 céntimo, sin mandar nada a nadie.
- Por dentro: `/admin/respuestas/ultimos` y `/admin/respuestas/contestar` en `social_auto.py`. Lo contestado a mano se guarda en `auto_event` sin `rule_id` y se borra a los 90 días como lo demás.
- Comprobado: batería entera en verde con una prueba nueva, y la pantalla de 320 a 1440 de ancho.
- Pendiente: la primera respuesta en una cuenta real, cuando Mustapha apruebe el texto. Ninguna respuesta automática está encendida.

### 28 dic 2026, 20:05 · Claude Code
- **Respuestas en Facebook: contesta a todos aunque Facebook no diga quién comenta.** Antes tomaba a todos los comentarios sin nombre por la misma persona y solo habría contestado al primero de cada vídeo. Las respuestas sin autor dentro de un hilo no se tocan (podrían ser de la propia página).
- Visto con las cuentas de verdad de Fixcal, solo leyendo: Instagram da comentarios y nombres en las 4; Facebook da los comentarios, casi todos sin nombre. Mensajes privados: 3 conversaciones en Facebook de Fixcal World y ninguna en las demás; falta saber si es que no tienen o que Meta no los enseña.
- Comprobado: batería entera en verde con otra prueba nueva. No se ha contestado a nadie.

### 28 dic 2026, 19:35 · Claude Code
- **Respuestas: botón «Comprobar» en las cuentas.** Lee los comentarios y los mensajes de cada cuenta del cliente y dice cuántos ha encontrado o el fallo que da la red. No contesta a nadie ni guarda nada, y no hace falta encender ninguna respuesta.
- **Fixcal Asesores: vueltas a conectar sus 4 cuentas de Instagram y 4 de Facebook con el permiso para contestar** (Mustapha dijo que sí). En Ajustes, «Permiso para contestar» queda marcado en Instagram y Facebook; YouTube, sin marcar.
- Por dentro: `/admin/respuestas/comprobar` en `social_auto.py` y `chats()` en `social_api.py`.
- Comprobado: batería entera en verde con una prueba nueva, y el botón de 320 a 1440 de ancho.
- Pendiente: la clave `ANTHROPIC_API_KEY` y probar con una persona que no esté en la app de Meta.

### 28 dic 2026, 18:30 · Claude Code
- **Respuestas automáticas con IA: el «ManyChat propio»** (Mustapha: «empecemos con el ManyChat para responder comentarios y mensajes con IA, hacerlo ya»). Sección nueva «Respuestas» en el menú del panel. Contesta comentarios de Instagram, Facebook y YouTube, y privados de Instagram y Facebook, en las cuentas de los clientes. **Sale todo apagado: no contesta a nadie hasta que se encienda una respuesta.**
- Dos maneras: **la IA** (lee cada comentario o conversación y escribe) o **textos fijos** (comentan una palabra y les llega el enlace). Con la IA, por defecto cada texto espera en «Esperan tu visto bueno»: se cambia, se manda o se descarta. También se puede dejar sola.
- La IA solo cuenta lo que el equipo escribe en «Qué tiene que saber». Quejas, cobros, temas delicados, cifras que no están en los datos, enlaces o teléfonos: nunca salen solos, se quedan para el equipo. Si alguien del equipo ya habla con esa persona por privado, la IA se calla. El primer privado dice siempre que es automático (lo pide la ley europea de IA) y los comentarios llevan 🤖 (se puede quitar).
- Cada persona recibe su propio enlace: se ve de qué vídeo viene, si lo abrió y si reservó (clipprofit.es y GoHighLevel solos; en la web de un cliente, pegando `static/reserva.js`). En Reservas sale de qué vídeo vino.
- Para no poner en riesgo las cuentas: 10 minutos entre respuestas públicas, tope al día, horario, una por persona y vídeo, y si la red avisa la cuenta se para sola.
- Ajustes (solo técnico): «Permiso para contestar» (qué redes lo piden al conectar) e «IA de las respuestas» (tres modelos, gasto de hoy y del mes, tope al día de 1 $). Equipo: permiso nuevo «Respuestas automáticas».
- **Cuesta dinero cuando se encienda:** cada respuesta de la IA, alrededor de 1 céntimo con la más lista y menos de una décima con la más barata. Clave en Railway: `ANTHROPIC_API_KEY`. Sin ella no gasta nada ni deja encender una respuesta con IA.
- App de Meta (cuenta Adrian Mollina): añadidos los permisos de comentarios y mensajes de Instagram y Facebook. Sin pedir revisión.
- Política de privacidad: apartado 2.4 (comentarios y mensajes), Anthropic como proveedor y 90 días de conservación.
- Por dentro: `social.py`, `social_api.py`, `social_auto.py`, `social_ia.py`, tablas `auto_rule` y `auto_event`, `api_token.scopes`, `landing_visit.auto_code`, librería `anthropic`.
- Comprobado: batería entera en verde (12 pruebas nuevas, con las redes y la IA simuladas) y las pantallas a 1440, 768, 390 y 320. **Sin probar todavía con cuentas ni con la IA de verdad:** falta la clave, volver a conectar una cuenta y ver si Meta deja escribir por privado a gente que no está en la app.

### 28 dic 2026, 14:59 · Claude Code
- **Campo «Web a la que llevan los enlaces» de la ficha del cliente** (Mustapha: «quita lo de tu landing y pon ejemplos de lo que se puede poner; no pongas ClipProfit, eso sería para el cliente»). Ahora sale «Ej.: suweb.com, wa.me/34600000000, calendly.com/cliente» y vale escribirlo sin https://. En el móvil, el campo va a todo el ancho y el botón debajo.
- No cambia: si se deja vacío, los enlaces siguen yendo a la web por defecto de Ajustes (o a clipprofit.es si tampoco hay).
- Comprobado: tests en verde, y el campo en PC y móvil (320 a 768).

### 28 dic 2026, 14:47 · Claude Code
- **Desplegable con todos los datos de cada clip** (Mustapha, con la captura de otra plataforma: «un desplegable con toda la información de cada clip, una gráfica de cómo ha ido creciendo y toda la información que puedas»). Al tocar la fila (o la flecha) se abre debajo. Está en la ficha del cliente («Últimos vídeos»), en la ficha de cada clipper y en Mis clips.
- Qué trae: vistas, me gusta, comentarios y compartidos (tocando cada uno cambia la gráfica), Acumulado/Diario, línea de rayas los días sin datos nuevos, línea «Mínimo para cobrar», todas las lecturas con lo que subió cada una, dinero (solo en campañas que pagan) y datos del clip (cuenta, fechas, próxima lectura, media al día, mayor subida, interacción, comparado con su cuenta, puesto).
- Si la cuenta está conectada, al final sale lo que da su red: Instagram (alcance, guardados, republicados, tiempo medio y cuántos se van al empezar), Facebook (alcance, tiempo medio, retención), YouTube (tiempo medio, retención, de dónde llega la gente, suscriptores; con 2 o 3 días de retraso). TikTok no da nada de esto a otras webs y se dice. Son las API oficiales, gratis; guardado 10 min. Si falla, no marca la cuenta como desconectada.
- Los días sin lectura no se inventan: en Acumulado el aviso dice «Sin datos nuevos este día» y en Diario sale «≈» con la media de esos días.
- Quién lo ve: el clipper, solo sus clips; los vídeos de clientes, quien tenga el permiso de clientes; un plan «solo lo veo yo» da 404 a los demás. El informe público del cliente no cambia.
- Por dentro: `clipdata.py` (puntos y trazos de la gráfica), `clip_info`, `clip_charts`, rutas `/clip/<id>/datos` y `/clip/<id>/red`, `official.video_extra`, `_clip_data.html`, `_clip_net.html`, `_clip_chart.html`, macros `clip_toggle` y `clip_frame`. Se carga al abrirlo, así las listas no van más lentas. Ojo: el panel pone `text-wrap` a los títulos y eso anula un `white-space:nowrap` normal; ahí hace falta `!important`.
- Comprobado: tests en verde (5 nuevos), PC y móvil a 320, 360, 375, 390, 430 y 768, con datos de ejemplo. Sin probar con una cuenta conectada de verdad: lo que da cada red.

### 26 dic 2026, 11:27 · chat
- **Elegir qué cuentas de Meta entran en un plan** (Mustapha: «una ventana para elegir qué cuentas meter para que no se meta todo de una»). Al conectar Facebook o Instagram en un plan, si el perfil tiene más de una cuenta sale una ventana con todas (foto, nombre, seguidores, buscador si hay más de 8, «Marcar todas») y solo entran las marcadas. Cancelar no guarda nada.
- Las que ya estaban en el plan salen fijas («Ya está») y se les renueva el permiso solas. Con una sola cuenta, entra directa. Clippers y Ajustes, sin cambios.
- Por dentro: `api_pick_*`, `plan_connect`, `plan_token`, `templates/admin/_api_pick.html`. La elección pendiente va cifrada en `Setting` («api_pick:…») y caduca a los 30 min.

### 25 dic 2026, 21:40 · Claude Code
- **Fuera la página «El enlace funciona»** (Mustapha: «mejor no pongas nada aquí, déjalo como estaba antes»). El enlace privado de GoHighLevel, abierto en el navegador, vuelve a dar 405: es lo normal, solo recibe avisos (POST). El enlace es el mismo y lo que recibe no cambia. No volver a ponerle una página.
- Comprobado: tests en verde.

### 25 dic 2026, 20:35 · Claude Code
- **El enlace de GoHighLevel ya no parece roto al abrirlo** (Mustapha lo abrió en el navegador y salía «405 Method Not Allowed»). Ahora dice «El enlace funciona» y dónde hay que pegarlo. Lo que recibe de GoHighLevel sigue igual.
- Comprobado: tests en verde, y la página en PC y móvil.

### 25 dic 2026, 19:45 · Claude Code
- **Reservas conectadas con GoHighLevel en los dos sentidos** (lo pide Felipe; Mustapha: «hazlo al pie de la letra»).
  - **De GoHighLevel al panel:** enlace privado (Ajustes → GoHighLevel → «Copiar enlace»). Lo que llega crea la reserva o pone al día la que ya está: datos, hora y estado. No repite la que se hizo en la landing con la misma persona y hora.
  - **Del panel a GoHighLevel:** estados nuevos Asistió, En seguimiento, No asistió y Cancelada, además de Cliente y Descartado. Cada uno deja una etiqueta en la ficha (`clipprofit-asistio`, `clipprofit-en-seguimiento`, `clipprofit-no-asistio`, `clipprofit-cancelada`, `clipprofit-cliente`, `clipprofit-descartado`) y quita la del estado anterior. Asistió, No asistió y Cancelada cambian también la cita, si se sabe cuál es. «Nueva» y «Contactada» no se mandan.
  - En la ficha de la reserva sale si se ha enviado o por qué no. Los fallos de paso se reintentan solos cada 10 min, durante 24 h. Si la persona no está en GoHighLevel, no se crea.
  - Una reserva cancelada deja libre su hora en el calendario de la landing.
- **Para quien toque el código:** `ghl.py` (su API) y en `app.py` «GoHighLevel (25 dic, Felipe)». Variables: `GHL_TOKEN` (Private Integration de la subcuenta, permisos `contacts.readonly`, `contacts.write`, `calendars/events.write`) y, si hiciera falta, `GHL_API_VERSION` (por defecto `v4`). La web de pruebas nunca envía.
- Comprobado: tests en verde con un GoHighLevel simulado; Reservas y Ajustes a 320, 360, 390, 430, 768 y 1366 px. **Sin probar con el GoHighLevel de verdad:** falta el acceso.
- Pendiente: que Felipe ponga el enlace en su GoHighLevel, `GHL_TOKEN` en Railway y hacer la prueba con ellos.

### 24 dic 2026, 12:20 · Claude Code
- **Informe del cliente: todos los vídeos, y 8 a la vista** (Mustapha: «deja 8 y un ver más», «poner todos los vídeos que elija ver el cliente, como nosotros en el panel»). En «Vídeos con más visitas»:
  - El desplegable de días (tope de 3 meses y 20 vídeos) pasa a ser el calendario del panel: 7 días, 14, 30, 3 meses, 6 meses, todo el tiempo o las fechas que elija. Solo cambia esa lista, no el resto del informe.
  - Salen los 8 más vistos y «Ver más vídeos (N)» va trayendo el resto hasta el último; luego «Ver menos». Igual en móvil y PC.
  - Empieza con el mismo periodo que el informe. Si nadie ha elegido días y ese mes no hay vídeos, se abre a 3 meses o a todo.
  - El PDF sigue llevando los 20 más vistos (o más, si el cliente ha abierto más).
- **Para quien toque el código:** `report_videos()` y la ruta pública `/informe/<token>/videos?dias=&desde=` en `app.py`; `templates/_rep_videos.html`; en `app.js`, «la lista de vídeos». Si se quita la sección «Vídeos» del informe, la ruta da 404.
- Comprobado: tests en verde; con 600 vídeos hasta el último sin repetir ni saltarse ninguno a 320, 375, 768 y 1366 px; dos fechas a mano, volver atrás, cambiar rápido de días, sin conexión y reintento, y el PDF. Sin probar en un iPhone real.

### 24 dic 2026, 11:55 · Claude Code
- **Botón deslizante en las secciones largas del móvil** (Mustapha: «donde secciones de una cosa ocupan mucho, esos botones que se deslizan, el típico de acumulado y diario»). En vez de ir todo apilado sale una parte y se cambia con el botón:
  - **Ficha del cliente:** Audiencia (Sexo, Edad, Países) y Por red (una por red). La página pasa de unos 5.800 a 4.200 px de alto.
  - **Informe del cliente:** Quién lo ve, En qué red te ven y Quién lo ve en cada red.
  - **Tráfico:** Quién entra (Dispositivo, País, Navegador) y Qué pulsan (Planes y llamada, Miran la página).
- En PC y en el PDF del informe no cambia nada: se ven todas las partes. En Audiencia sale primero la primera parte que tenga datos.
- **Arreglado de paso:** en tableta (768 px) la tabla de redes del informe se salía por la derecha; a 320 px se partían palabras.
- **Para quien toque el código:** `templates/admin/_pn_sw.html` (macros `sw` y `sp`) y al final de `static/panel-pro.css` («Partes de una misma cosa»). Filtro nuevo `net_short` (nombre corto de la red).
- Comprobado: tests en verde; tocando cada botón a 320, 375 y 700 px; volver atrás, girar el móvil, PDF desde el móvil, clientes sin datos de sexo o sin audiencia; y PC comparado con la versión anterior. Sin probar en un iPhone real.

### 23 dic 2026, 23:30 · Claude Code
- **El panel, entero en el móvil** (Mustapha: «adapta la web a móvil lo mejor posible», «solo la parte del panel»). Repasadas todas las pantallas del panel nuevo con sus menús, ventanas y formularios:
  - Título y botón en la misma línea, botones principales de lado a lado, ventanas casi a todo el ancho con el título y la × siempre a la vista, y campos que no hacen zoom en iPhone.
  - **Clientes, Cuentas, Informes, Reservas, Anuncios y Tráfico:** una fila corta por elemento, con lo importante. Los nombres muy largos bajan a otra línea.
  - **Equipo:** «Editar» abre una ventana (permisos y «Quitar del equipo») en vez del desplegable que se salía. Vale también en PC.
  - **Gráficas:** en el móvil salen menos fechas para que no se pisen; con más de 13 puntos también en PC.
  - **Tableta, móvil tumbado y ventana estrecha (641-1340 px):** varias tablas se cortaban por la derecha. Ahora se van quitando las columnas menos importantes (`@container tbl`). «Por red» con cuatro redes va 2 y 2.
  - **iPhone tumbado:** la muesca de la cámara ya no tapa el borde del panel (`safe-area-inset`).
  - La campanita no sale en el móvil. «Más» ya no lleva número.
- **«Tu cuenta» dentro del panel**, también en PC: antes se perdía la barra y no había forma de volver.
- **Arreglado de paso:** la foto elegida en «Nuevo cliente» (y la de perfil y la portada) salía rota antes de guardar, porque la política de seguridad no deja `blob:`; ahora se lee como `data:` (`verFoto()`). El menú «···» y el del perfil se quedaban fuera de la pantalla con el móvil tumbado. Una gráfica sin datos ya no repite ceros en el eje.
- **Para quien toque el código:** lo del móvil está al final de `static/panel-pro.css` («el panel en el móvil»). `.pn-mob` solo sale en el móvil y `.pn-pc` solo en PC. No anidar `:has()` dentro de `:has()`: el navegador tira la regla entera.
- Comprobado: tests en verde; todas las pantallas a 320, 360, 375, 390, 430 y 768 px, tumbado (812×375) y 15 anchos entre 600 y 1341; con datos de prueba, con nombres larguísimos, con el panel vacío y entrando como persona del equipo; y crear cliente, persona, enlace y sección, editar informe y cambiar una reserva con toques. PC comparado con la versión anterior.
- **Pendiente:** no se ha probado en un iPhone de verdad (Safari), solo en Chrome con tamaño de móvil. Las páginas públicas no se han tocado.

### 22 dic 2026, 18:42 · Claude Code
- **Las mismas visitas en todo el panel** (Mustapha: «arregla el último»). Antes Clientes, Cuentas, Informes y Resumen sumaban solo los vídeos publicados en los últimos 30 días (7,4 M en la demo) y la ficha y el informe, todas las visitas ganadas en esos días (7,8 M). Ahora todas usan lo de la ficha, también el número de vídeos, el «Cambio %», la mini gráfica de Clientes y la gráfica del Resumen.
- En el Resumen, la tabla de clientes sigue el periodo elegido arriba (antes siempre eran 30 días).
- «Cambio %» solo sale si se tiene entero el periodo de antes, como en el informe.
- **Para quien toque el código:** todo sale de `plan_gained()` (serie de `campaign_analytics`, guardada 2 minutos). No volver a sumar `Submission.views` por fecha de publicación para «visitas del periodo».
- **Pendiente:** las cifras de los clientes reales cambian un poco al subir esto; es lo esperado. El panel antiguo no se ha tocado.

### 22 dic 2026, 17:55 · Claude Code
- **Auditoría antes de la entrega** (Mustapha: «revisando todo, hasta la mínima cosa, y si notas un fallo arréglalo»). Arreglado:
- **Móvil:** en la ficha de un cliente no se veía su nombre. Informes cortaba los textos, los iconos de redes salían separados en Clientes, había botones pegados a las tarjetas y «Acumulado» se salía. Los campos pequeños ya no hacen zoom en iPhone.
- **Datos:** si una red corrige visitas a la baja, el total del informe ya suma lo mismo que sus redes y cuentas (`_no_dips`). Las fechas de los vídeos van en hora de España, y la gráfica de vídeos no se corre un día de madrugada.
- **Estado de las cuentas:** una cuenta que no se ha podido leer en 3 días dice «Sin leer», no «Sin publicar».
- **Permisos:** un plan «solo lo veo yo» tampoco se puede ver ni tocar por el número de un vídeo o de una cuenta.
- **Plan:** con un nombre de cliente muy largo ya no se corta el plan (se recorta el nombre).
- **Textos:** plurales («1 visita»), «visitas» en vez de «vistas», tuteo en Tráfico, «Interacción» en vez de «Engagement», y el informe dice que las visitas se actualizan una vez al día, que es lo real. «Por red» avisa de que cuenta desde el principio.
- **Accesibilidad:** nombre en los botones de Informes en móvil y más contraste en textos grises.
- Comprobado: tests en verde, 101 páginas recorridas sin errores, y PC y móvil (375) con datos de prueba.
- Pendiente de decidir: «Visitas 30 días» en Clientes suma los vídeos publicados en esos días y la ficha suma las visitas ganadas en esos días, por eso no dan el mismo número. Los logos de clientes (`/portada/<id>`) se abren sin sesión.

### 22 dic 2026, 17:08 · Claude Code
- **Informe: «Clics de tus cuentas»** (Mustapha: «también clics de las cuentas»): sección nueva con los clics y las personas de cada cuenta, de más a menos. Tiene su casilla en «Editar informe» y sale también en el PDF y en móvil. Los clics ya no se repiten en «Tus cuentas». Si en el periodo no hay clics, la sección no sale.
- **Informe: ver más cuentas** (Mustapha): el botón va al final de la lista, no en medio, y abierto dice «Ver menos».
- Comprobado: tests en verde, PC, móvil (375) y PDF con datos de prueba.

### 22 dic 2026, 16:52 · Claude Code
- **Botón para editar el informe** (Mustapha: «quiero que haya un botón en informe»): «Editar» en cada cliente de la sección Informes y también arriba en el propio informe. Abre la misma ventana de la ficha (`_rep_edit.html`) y al guardar vuelve a donde estabas.
- El botón solo sale con la sesión abierta y el permiso de Clientes (`can_edit_report()`). El cliente, con su enlace, no lo ve.
- Comprobado: tests en verde, PC y móvil (375) con datos de prueba.

### 22 dic 2026, 16:30 · Claude Code
- **Informe del cliente** (Mustapha):
  - «Los que mejor han funcionado»: la red va destacada sobre la portada, con su icono, su color y su nombre.
  - «Vídeos con más visitas»: desplegable de días (7, 15, 30 días o 3 meses, que es el máximo). Empieza en 30 días y cambia al momento, sin recargar. Son los 20 más vistos de los publicados en esos días, y dice cuántos hay en total (`report_videos()`). Antes salían los 20 más vistos desde el principio.
- Comprobado: tests en verde, PC, móvil (375) y PDF, con datos de prueba.

### 22 dic 2026, 16:22 · Claude Code
- **Estado de las cuentas según el plan del cliente** (Mustapha: «que determine si falla o no por el plan que haya seleccionado al elegir el cliente»):
  - El plan elegido al crear el cliente se guarda en `plan_accounts` y `plan_videos`. Los clientes de antes lo sacan del nombre del plan si lo lleva escrito (`plan_quota()`).
  - `plan_state()` compara los vídeos de los últimos 7 días de cada cuenta con los que tocan: «Al día» desde el 80 %, «Va atrasada» por debajo, «Sin publicar» si no hay ninguno. Con menos de 2 días, «Recién añadida». Debajo sale la cuenta («10 de 14 vídeos en 7 días»).
  - Una caída fuerte de visitas ya no cambia el estado si el cliente tiene plan: sale como nota («Visitas −94 %») y sigue en los avisos del Resumen.
  - Botón «Plan contratado» en la ficha, para ponerlo o cambiarlo. Los clientes sin plan siguen con la regla de antes y en Cuentas sale «Cliente sin plan».
- **Informe editable** (Mustapha): botón «Editar informe» en la ficha, con siete secciones para enseñar u ocultar. Se guardan las ocultas en `report_hide`. Vale también para el PDF.
- **Tráfico: secciones de enlaces** (Mustapha): crear, cambiar de nombre y quitar secciones, y mover enlaces entre ellas. Al quitar una sección sus enlaces se quedan, sin sección.
- **Reservas**: las respuestas del formulario salen como ficha (dato y respuesta), no como un bloque de texto (`lead_facts()`).
- Comprobado: tests en verde, PC y móvil (375) con datos de prueba.
- Pendiente: poner el plan a los clientes antiguos que salgan como «Cliente sin plan».

### 22 dic 2026, 16:12 · Claude Code
- **Informe del cliente** (Mustapha):
  - «Los que mejor han funcionado» lleva arriba a la derecha «Ver más», que desliza hasta «Vídeos con más visitas» (`data-slide` en app.js).
  - «Vídeos con más visitas»: cada vídeo con su portada, su texto como título, la cuenta, la fecha y sus cifras. Se pulsa la fila entera.
  - «Tus cuentas»: las mismas filas que la ficha del cliente en el panel, con foto. La foto sale de `/informe/<token>/foto/<id>`, sin sesión y solo para las cuentas de ese plan.
  - Una cuenta sin nombre que solo tiene un número (id interno de la red) sale como «Cuenta de TikTok» (`report_name()`). Si la red da su nombre, sale el nombre.
  - Fuera «Cuándo funcionan mejor» y «Desde que empezamos», también del código.
- En móvil las filas enseñan solo las visitas, como en el panel.
- Comprobado: tests en verde, PC, móvil (375) y PDF, con datos de prueba.

### 22 dic 2026, 16:04 · Claude Code
- **Tráfico: tablas de abajo resumidas** (Mustapha vio la propuesta y dijo «aplícalo»), `traffic_view()`, solo en el panel nuevo:
  - «De dónde vienen, en detalle» se quita y se junta con «De dónde vienen»: cada red dice debajo qué orígenes suma, y los buscadores van juntos.
  - «Qué pulsan»: barras en dos grupos (planes y llamada / miran la página). Los botones de agendar llamada se suman. Cookies, flechas y vídeo pasan a «Otros clics».
  - «Qué plan reservan»: reservas por plan. Sin la columna «Lo miran»; los clics de un plan solo salen si los hay.
- `source_network()`: «Ig» y «clipprofit.es/ig» cuentan como Instagram, y «clipprofit.es» como Directo (vale también para el panel de siempre).
- Los botones se clasifican por su texto (`_BTN_KINDS`): si la landing estrena uno raro, sale en «Miran la página».
- **Informe del cliente** (Mustapha): fuera la tarjeta oscura; queda solo el título encima de la gráfica, y «Visitas» es la primera cifra de esa gráfica. Se van con la tarjeta visitas al día, media, mejor día, interacción y cuentas activas del total (media e interacción siguen por red).
- **Gráficas con cifras**: un solo color (azul) en todas las cifras, y el cambio de una a otra pasa de 0,52 s a 0,18 s (en todo el panel).
- Comprobado: tests en verde (1 nuevo), PC y móvil (375) sin desbordes, con datos de prueba.

### 22 dic 2026, 15:54 · Claude Code
- **Informe del cliente con todos los datos** (Mustapha: «todos los datos que puedas poner»), `report_extra()`: cambio contra el periodo anterior; visitas al día, media por vídeo, mejor día, interacción, cuentas activas y seguidores; gráfica de vídeos, me gusta, comentarios y compartidos; cada red y cada cuenta con sus cifras del periodo (y los clics de su enlace, si hay); qué días y horas funcionan mejor (con 10 vídeos o más); audiencia de cada red; los 20 vídeos con más visitas ya a la vista con sus datos; y lo que se lleva desde el principio. Colores por red. Ojo: el cliente ahora ve los clics de los enlaces de sus cuentas.
- `campaign_analytics(split=True)` da las métricas por día de cada cuenta; solo la usa el informe.
- **Cifras que cambian la gráfica** (Tráfico e informe): la raya azul ya no se anima al salir, solo al entrar (Mustapha, vídeo).
- Comprobado: tests en verde (1 nuevo), PC, móvil (375) sin desbordes y PDF. Audiencia vista con datos ficticios en la base local de pruebas.

### 22 dic 2026, 15:46 · Claude Code
- Tráfico de la landing (panel nuevo), Mustapha: «no me ha gustado que pongas todo azul, se ve muy básico, devuélvele el color». Vuelven los colores de antes en recorrido, botones, secciones, «Quién entra» y «Cuándo entran», y en «De dónde vienen» cada red lleva el suyo. La gráfica de arriba sigue en azul.
- Comprobado en PC y móvil (375) y tests en verde.

### 22 dic 2026, 15:15 · Claude Code
Panel nuevo, Mustapha eligió de la propuesta de diseño: informe del cliente, Tráfico de la landing y Reservas.
- **Informe del cliente** (`report_plan.html`): arriba, en azul marino, «Tus vídeos se han visto N veces en 30 días» con vídeos, me gusta, comentarios y la gráfica por día; debajo los 4 mejores vídeos publicados en el periodo con su portada, «En qué red te ven», «Quién lo ve» y los 20 vídeos con más visitas, plegados. Las visitas por red son ahora **del periodo elegido** (antes eran las de siempre y no cuadraban con el total). La gráfica acaba en el último día leído, sin caer a cero. Ya no salen aquí cuentas activas, ni me gusta/comentarios/compartidos y audiencia de cada red por separado: siguen en la ficha del cliente, que no cambia.
- **Reservas** (`admin/ag_leads.html`, `lead_groups`): lista por fecha de llamada (Próximas, «Falta apuntar qué pasó», Sin hora, Anteriores), filtros por estado y la ficha al lado; en el móvil se abre debajo de su línea. Al cambiar el estado se vuelve a la misma reserva. «Cliente» es el estado `convertida` de siempre.
- **Tráfico** (`admin/ag_traffic.html`, `landing_before`): tres cifras (visitantes, bajan hasta la mitad, reservan) que cambian la gráfica, con el periodo anterior en línea de puntos si hay datos de él entero; «De dónde vienen» con barras; todo en el azul del panel. El resto de bloques siguen.
- El panel antiguo sigue igual (`leads.html`, `traffic.html`). Piezas nuevas: macro `tabs` y `prev` en `_pn_charts.html`, `_pn_aud.html` (audiencia, la usan ficha e informe) y `_pn_hours.html` (horario de llamadas).
- Comprobado: todos los tests en verde (3 nuevos), PC y móvil (375) sin desbordes, y el PDF del informe. Sin comprobar: portadas y audiencia reales a la vista (la web de pruebas no tiene).
- Pendiente: Anuncios, Mustapha solo quiere una parte de la propuesta; falta que diga cuál.

### 21 dic 2026, 19:30 · chat
- Mustapha: «quita los datos de demostración por defecto». Al arrancar, una sola vez (ajuste `aud_demo_off_21dic`), se borra toda la audiencia inventada (`AudienceStat.demo`, `purge_demo_audience`), también la del 89 % de España de Fixcal. La audiencia de las APIs y el retoque manual de Ajustes no se tocan. El botón de Panel técnico → Datos → «Por campaña» para ponerla sigue existiendo (solo el técnico).

### 21 dic 2026, 18:40 · chat
Ficha del cliente e informe (panel nuevo), Mustapha: «muestra los datos reales que da cada API; las redes sin esos datos, con la media de las que sí; sin cuentas conectadas, vacío»:
- Audiencia solo con lo que dan las APIs (`audience_real`, `audience_for(real_only=True)`): ya no cuenta la audiencia de demostración (la de Fixcal deja de verse si no tiene cuentas con API de Instagram o YouTube). El retoque manual de Ajustes (`aud_fix`) sigue mandando.
- Redes sin audiencia (TikTok siempre; Facebook desde que Meta quitó los datos demográficos de las páginas el 12 mar 2026): la media de las que sí, con «Estimación» en su tarjeta y una línea en Audiencia.
- «Por red» añade seguidores (`CampaignAccount.followers`, se leen una vez al día con la audiencia, `save_followers`; YouTube pide ahora también `statistics` para los suscriptores), me gusta, comentarios, compartidos (YouTube y Facebook: «—», la API no los da) y cuántas cuentas van con API.
- Web de pruebas: la demo marca Instagram y YouTube como si vinieran de la API, para ver la estimación.
- Comprobado: tests en verde (nuevo `test_plan_audience_real_with_estimate_for_networks_without_data`), capturas en PC y móvil (375) sin desbordes. Sin comprobar con cuentas reales: los seguidores aparecen tras la próxima lectura de audiencia (o al conectar).

### 21 dic 2026, 17:31 · Claude Code
- Panel nuevo, barra lateral: cambiar de sección tardaba (Mustapha). Al quitar el `href` de los enlaces (para que no salga la dirección abajo), Turbo dejó de pedir la página al pasar el ratón. Ahora `app.js` le avisa con un enlace gemelo escondido (ese sí tiene `href`) al pasar el ratón, al tocar o al llegar con el teclado: al pulsar, la página ya está descargada (una sola petición). La sección pulsada se marca al instante. La dirección sigue sin salir abajo.
- Test: `test_panel_nuevo_barra_adelanta_la_pagina`. Comprobado en el navegador: una petición, cambio en ~80 ms en local.

### 21 dic 2026, 16:25 · Claude Code
**Auditoría completa del panel** (Mustapha: «audita todo: diseño, código, seguridad… y ejecuta los cambios»). Cinco repasos (accesos, datos, código del panel, plantillas/CSS, JavaScript) y un repaso a ojo en PC y móvil.
- **Fallos gordos:** borrar un cliente con vídeos daba siempre error 500 y no borraba nada (ahora borra, y también sus clics). El botón «Ver» de Informes estaba escondido (`.m-ic` en la lista de iconos ocultos de `panel-pro.css`). Un horario de llamadas mal puesto (25:00, día 12) tumbaba `/reservar` o Reservas: ya no se guarda y `book_cfg()` vuelve al de siempre; el cambio de horario ahora sí queda en Actividad.
- **Seguridad, accesos:** la web de pruebas usa otra clave y otras cookies (`stg_session`): su sesión ya no vale en la de verdad aunque compartan `SECRET_KEY`. El código de Google solo vale 120 s. Equipo: «anuncios» ya no conecta/desconecta Meta Ads; lo de `TECH_ENDPOINTS` no lo abre nadie que no sea administrador (Equipo sigue abierto a los administradores); el buscador no enseña clippers sin permiso; los planes privados (`private_to`) se cierran también por las rutas viejas (`_private_guard`); altas, cambios y bajas del equipo quedan en Actividad; quien entra sin «Resumen» va a su primera sección (antes 403) y no pasa por «Crea tu perfil». `safe_next` quita tabuladores («/<tab>/otra.web»). Páginas de `/admin` con `Cache-Control: no-store`.
- **Seguridad, datos:** la red de un clip se saca del dominio (`detect_platform`): antes valía con que «youtube.com» saliera en cualquier parte y se podía hacer que el servidor pidiera direcciones internas; yt-dlp ya no abre enlaces que no sean de una red. `public_host` mira a dónde apunta un nombre y rechaza IPs escritas raras. Fotos de más de 40 megapíxeles no se abren. `/go`, `/l` y `/api/landing` usan la dirección de ProxyFix (no la cabecera que escribe quien llama) y `/go` y `/l` tienen tope por hora. `/reservar`: máximo 2 llamadas futuras por correo/teléfono y 30 reservas por hora entre todos. JSON que no es un objeto, direcciones mal escritas, «días» no numérico o un fallo de red de Meta ya no dan 500. Presupuesto negativo no se guarda. Imágenes de fuera solo se sirven como jpeg/png/webp/gif/avif.
- **Cifras:** Resumen, «gastado vs. periodo anterior» contaba como «antes» lo gastado después del periodo; «clientes ganados» no tenía fecha de fin. `eur` pone el punto de los miles.
- **JavaScript:** al volver con «Atrás» ya no se quedan muertos los widgets (`dataset.ready` → propiedad; filas de cuentas, asistente, autoguardado, chat, botones en fila); avisos flotantes no reaparecen; el atajo «A» de revisión no actúa con una ventana abierta ni sobre el índice de la lista anterior; «Añadir cuenta» no salta arriba; el informe de fallos no guarda la dirección con claves; el formulario de reserva no esconde un campo que llega mal escrito.
- **Diseño:** lista de Clientes sin cortes entre 861 y 1340 px; dos columnas apiladas entre 901 y 1180 px; Tráfico y Ajustes en móvil; campaña de anuncios («Día a día» con «Ver más días»); foco de teclado visible (barra, periodo, cerrar ventana, campos en azul); grises más legibles; avisos y calendario sin negro; mismo color por cliente en todas las páginas (`client_color`); menú de perfil del panel sin Ganancias/Ranking/Soporte; títulos «Clientes» y «Reservas»; «tus enlaces» en vez de «vuestros».
- Tests: `test_auditoria_*` (8). **Sin hacer, para decidir:** rotar `SECRET_KEY` de producción si alguna vez se copió a la de pruebas; la web de pruebas sigue dando acceso de técnico a quien tenga la dirección; quitar código muerto (apuntes a mano de anuncios, `ag_daily_views`…); rendimiento con planes de >10.000 vídeos (ficha e informe ~1,3 s); el «% de cambio» de visitas compara vídeos nuevos con viejos y tiende a salir negativo.

### 21 dic 2026, 15:15 · Claude Code
- Panel nuevo, pestañas de las gráficas (Anuncios: «Gasto y reservas / Clics y visitas / Coste por reserva»): la pestaña elegida salía en blanco. La capa blanca de la pastilla antigua (`.pill-sh`, la crea `app.js`) seguía encima del texto; `panel-pro.css` solo escondía `.pill`. Ahora esconde las dos.
- Ficha del cliente (panel nuevo): el «Informe del cliente» va al final del todo, después de «Clics de cada cuenta» (Mustapha). «Ajustes del plan» sigue en su fila de botones.
- Test: `test_panel_nuevo_informe_al_final_y_pestanas_sin_capa_blanca`.

### 21 dic 2026, 14:51 · Claude Code
- Panel nuevo: al pasar el ratón por la barra lateral ya no sale la URL abajo a la izquierda (Mustapha: «quita esto»). Esa barrita la pinta el navegador con cualquier enlace con `href`, así que `app.js` quita el `href` de los enlaces de la barra (y del logo) al cargar, lo guarda en `data-cp-href` y navega con Turbo al pulsar. Siguen siendo enlaces (`role="link"`, Tab y Enter) y Ctrl/Cmd/Mayús-clic o clic central abren en otra pestaña. Solo en la barra lateral; el resto de enlaces de la web siguen igual. Test: `test_panel_nuevo_barra_sin_url_al_pasar_raton`.

### 21 dic 2026, 12:46 · Claude Code
- El resto del panel nuevo se ajusta a la barra flotante (Mustapha: «un ligero margen arriba y ese tipo de cosas»): el contenido tiene más aire arriba (34 px) para que el título case con el logo, la barra tiene las mismas esquinas que las tarjetas (18 px), y los grises cálidos de `panel-pro.css` pasan a sus equivalentes fríos (fondo #eef1f6, líneas #e6e9ef/#eceff4/#e8ebf0, fondos suaves #f7f9fc/#f1f4f8) para que todo vaya con el azul.
- Lo que se quedaba pegado debajo de la antigua barra de arriba (menús laterales y cajas fijas a 84-92 px) ahora se pega a 24 px en el ordenador.
- Comprobado en la web de pruebas a 1280×800 (Resumen, Clientes, Ajustes) y en el móvil (375 px, sin desbordes).

### 21 dic 2026, 12:33 · Claude Code
- Barra lateral nueva del panel: opción 2 de las maquetas `muestras-dashboards/clipprofit/barras-referencias` (barra flotante), elegida por Mustapha. Vuelve lo de 81c8a73 (sin barra de arriba en el ordenador, barra azul noche con el logo mediano arriba y su perfil abajo, sin buscador ni campana, test `test_panel_nuevo_barra_lateral_con_logo_y_perfil`) y además la barra es una tarjeta flotante: 12 px de margen, esquinas de 16 px y sombra, sobre un fondo gris frío (#eef1f6) en vez del gris cálido. Columna de 272 px.
- En el móvil, la hoja «Más» ya no enseña el logo ni el perfil de la barra (salían sin estilo); la cabecera del móvil sigue igual.
- Comprobado en la web de pruebas a 1280×800 (resumen, al bajar la barra se queda fija, menú del perfil abierto) y en el móvil (375 px, hoja «Más» abierta, sin desbordes).

### 20 dic 2026, 19:15 · Claude Code
- Mustapha pidió volver el panel como antes: se deshace la barra lateral azul noche (entradas de 18:41, 19:00, 19:05 y 19:10). `base.html`, `panel-pro.css` y `tests/test_platform.py` vuelven a como estaban antes de 7494c36: otra vez la barra de arriba con logo, buscador, campana y avatar, y la barra lateral blanca. Se quita el test de la barra nueva. Comprobado en la web de pruebas en PC.

### 20 dic 2026, 19:10 · Claude Code
- Barra lateral del panel nuevo más ancha, como pidió Mustapha: de 248 a 284 px en el ordenador (`.adm` en el bloque del final de `panel-pro.css`). Comprobado en la web de pruebas a 943 px de ancho: el contenido cabe sin desbordar. En el móvil no cambia.

### 20 dic 2026, 19:05 · Claude Code
- Logo de la barra lateral un poco más grande que en el cambio anterior («no tan pequeño»): icono de 25×19 px y nombre a 14,5 px, un punto medio entre el de antes (34×26 y 18 px) y el pequeño. Solo CSS (`.pn-brand` en `panel-pro.css`). Comprobado en la web de pruebas en PC.

### 20 dic 2026, 19:00 · Claude Code
- Logo de la barra lateral del panel nuevo mucho más pequeño, como pidió Mustapha: icono de 18×14 px y nombre a 12,5 px (antes 34×26 y 18 px). Solo CSS en `panel-pro.css` (`.pn-brand`). Comprobado en la web de pruebas en PC; en el móvil no cambia.

### 20 dic 2026, 18:41 · Claude Code
- Barra lateral nueva del panel (opción A de las maquetas `muestras-dashboards/clipprofit/barras-sin-arriba`, elegida por Mustapha). En el ordenador ya no hay barra de arriba: la barra lateral ocupa toda la altura en azul noche (#101a2e), con el logo arriba, la sección activa con raya blanca a la izquierda y fondo degradado, y abajo su perfil (avatar, nombre y correo), que abre el mismo menú de la cuenta hacia arriba. Se quitan el buscador y la campana, como pidió.
- `base.html`: el menú de la cuenta se guarda en `pm_body` y se usa en la barra de arriba y en el perfil de la barra lateral (`.pn-me`); el logo va en `.pn-brand`. Solo en el panel nuevo. Estilos al final de `panel-pro.css`, solo a partir de 901 px: en el móvil sigue la cabecera de siempre y la barra de abajo.
- Test nuevo: `test_panel_nuevo_barra_lateral_con_logo_y_perfil`. Comprobado en PC (resumen y ficha de cliente, menú del perfil abierto) y en el móvil (375 px, sin cambios y sin desbordes).

### 20 dic 2026, 17:38 · Claude Code
- Arreglo de las gráficas que se transforman (Diario/Acumulado y Visitas/Me gusta/…). Mustapha mandó un vídeo: al pulsar rápido, quedaba marcada una pestaña con la gráfica de la otra, y la línea podía quedarse deformada. Ahora, si se cambia a mitad, la línea sale desde donde está hacia la pestaña marcada (también de vuelta a la de antes), y la línea y el eje originales se guardan una sola vez (`pnMorph`/`pnPanes` en `app.js`).
- Comprobado con 16 rondas de 12 pulsaciones al azar en la ficha del cliente: siempre se ve la gráfica marcada y ninguna línea cambia. Solo JS (sin test de pytest).

### 20 dic 2026, 17:26 · Claude Code
- El informe que se manda a cada cliente (`/informe/<token>` de un plan) tiene ya el estilo del panel nuevo (lo pidió Mustapha). Usa las mismas piezas que la ficha del cliente (`admin/_pn_plan.html`): cifras, gráfica azul con sus pestañas, audiencia, «Por red» y selector de periodo. Debajo, «Lo mejor del plan» y «Vídeos con más visitas». No lleva menú ni nada del admin, y se ve igual sin iniciar sesión (`report_plan.html`, `pn_public` carga `panel-pro.css`).
- El informe de las campañas de creadores (`report.html`) sigue como estaba.
- Comprobado en PC (1152 px) y en móvil (375 px), sin desbordes, y el periodo cambia las cifras. Test nuevo `test_informe_del_plan_con_estilo_del_panel`.

### 20 dic 2026, 17:05 · Claude Code
- Arreglo (Mustapha mandó un vídeo: la ficha del cliente se movía de lado a lado). Los radios ocultos de las pestañas de «Clics de cada cuenta» heredaban `width:100%` y salían por la derecha: la página era más ancha que la pantalla. Ahora miden 1 px. Repasadas todas las páginas del panel a 1440 px y la ficha en móvil: ninguna se sale. Solo CSS (sin tests nuevos).

### 20 dic 2026, 17:15 · chat
- Menú del panel (Mustapha): fuera los enlaces del final del menú lateral: «Ver el panel antiguo» (panel nuevo) y «Volver al panel nuevo» / «Ver la web como clipper» (panel antiguo). El técnico sigue pudiendo cambiar desde el menú de su perfil («Panel antiguo» / «Panel nuevo»).

### 20 dic 2026, 17:05 · chat
TikTok con varias sandbox (Mustapha, solo mientras TikTok revisa la app; cada sandbox admite 10 cuentas, hasta 5 sandbox = 50):
- Claves de la sandbox 1 en `TIKTOK_CLIENT_KEY/SECRET` (como siempre); las demás en `TIKTOK_CLIENT_KEY_2`/`TIKTOK_CLIENT_SECRET_2` … `_5` (las pone Mustapha en Railway).
- Con más de una puesta, «Conectar TikTok» pregunta antes «¿En qué sandbox está esta cuenta?» (`tt_sandbox.html`). Con una sola, todo igual que antes.
- El permiso de renovar se guarda con «sb2|» delante para renovarlo con las claves de su sandbox (`official.tiktok_keys`, `tiktok_slots`, `_tt_split`, `_tt_join`). Leer vídeos no cambia.
- También en Railway: SUPPORT_EMAIL puesto (correo de Felipe) para la revisión de las redes.
- Test nuevo `test_tiktok_several_sandboxes`. Sin probar con TikTok de verdad (faltan las claves de la 2.ª sandbox).

### 20 dic 2026, 16:32 · Claude Code
Anuncios (panel nuevo, ya el de todos):
- «Mejor campaña» ya no se ve vacía: añade lo gastado y debajo «Coste por reserva de cada campaña», con una barra por campaña (la mejor resaltada; las que no tienen reservas, al final).
- Embudo algo más a la derecha y un poco más ancho por abajo (no corta «Llamadas reservadas»).
- «Cuánto vale un cliente» pasa a «Lo que paga cada cliente», centrado: cuota al mes y meses que se queda de media; el valor del cliente es cuota × meses (`ads_client_month`, `ads_client_months`; `ads_client_value` se guarda igual con el total). También en Ajustes. Si solo había el valor de antes, cuenta como un mes.
- Comprobado: PC (1366) y móvil (375) sin desbordes; el formulario abre y guarda. Test nuevo `test_valor_cliente_mensual_y_mejor_campana`.
- Ojo: en la web real el valor que hubiera se lee como «X € al mes, 1 mes» hasta que se ponga la cuota y los meses.

### 20 dic 2026, 16:19 · Claude Code
**El cambiazo** (Mustapha: «el panel admin sea el panel de prueba y el panel de prueba sea el panel de admin el que todos ven»). En la web real:
- El panel nuevo es el de todos los admins y del Equipo. `panel_nuevo()` da sí a cualquier admin; solo el técnico puede pasar al **panel antiguo** desde su perfil («Panel antiguo») o desde abajo del menú («Ver el panel antiguo»); en el antiguo tiene «Volver al panel nuevo». Ajuste `panel_antiguo:<id>` (el `panel_prueba:<id>` de antes ya no se usa).
- Los mods y los clippers siguen como estaban (los mods con sus pantallas de siempre).
- Cuentas, Informes, Anuncios y Equipo ya no son solo del técnico: los abre cualquier admin dueño. **Ajustes sigue siendo solo del técnico**, con lo que cuelga de él (datos de ejemplo, conectar Meta Ads).
- Tests: `client_for` deja a cada admin en el panel antiguo para las pruebas de siempre (`panel="nuevo"` para lo contrario). Actualizados los tests del interruptor.
- Ojo: si `TECH_EMAILS` no está puesto en Railway, todos los dueños cuentan como técnico (ven Ajustes y pueden volver al antiguo).
- Comprobado: tests en verde. No comprobado en el navegador sobre la web real (la de pruebas siempre enseña el nuevo).

### 20 dic 2026, 15:54 · Claude Code
Panel de prueba:
- Clientes: fuera la columna «Estado» (Va bien / Atención / Revisar) y más aire antes de la mini gráfica.
- Equipo: el rol va en su propia columna, centrado; «Editar» aparte a la derecha.
- Ficha del cliente, «Clics de cada cuenta»: una pestaña por red (clics, personas y barra de cada red, la que más trae primero) y debajo solo las cuentas de esa red. El final de cada enlace se puede cambiar (escribes y sale «Guardar»; 2-40 letras sin acentos, números o guiones, sin repetir). Al guardar vuelve a la misma red. `CampaignAccount.go_code` pasa a 40 caracteres (en Postgres se amplía sola al arrancar).
- Comprobado: PC (1366) y móvil (375), sin desbordes; cambiar un enlace probado en el navegador. Test nuevo `test_enlaces_por_red_editables`.
- Pendiente: comprar el dominio neutro y poner `GO_DOMAIN`.

### 20 dic 2026, 15:22 · Claude Code
Panel de prueba:
- Ajustes es una sola lista larga, sin secciones. Cada fila lleva icono, qué es y su botón o campo a la derecha: cómo se leen los datos, última lectura (Leer ahora), estado de cada red, Meta Ads, **cuánto vale un cliente** (nuevo aquí), **web por defecto de los enlaces de las cuentas** (nuevo: `go_default`, la usan las cuentas sin web propia en su ficha), dominio de los enlaces, Equipo, datos de ejemplo, cada cliente (se abre para editar nombre, plan y audiencia), aviso legal y copia de seguridad.
- Ficha del cliente: «Clics de cada cuenta» pasa al final.
- Embudo de Anuncios: silueta de embudo de verdad con lados curvos y degradado, chapitas con el % que pasa entre tramos y, abajo, de la primera a la última fase.
- Gráficas: al cambiar de métrica o de Diario/Acumulado, la línea se transforma moviéndose hasta la nueva (`pnMorph` en app.js), sin animación de entrada. Con «reducir movimiento» cambia sin animar.
- Equipo: columna «Rol» y más margen a los lados de la tabla.
- Comprobado: PC (1366) y móvil (375), sin desbordes; la transformación de la gráfica probada en el navegador. Tests en verde (nuevo `test_ajustes_lista_larga`).
- Pendiente: comprar el dominio neutro y poner `GO_DOMAIN`.

### 20 dic 2026, 14:46 · Claude Code
- Panel de prueba (Mustapha):
  - Todos los periodos con el selector de Tráfico (calendario a la izquierda y lista: 7, 14, 30 días, 3 y 6 meses, rango personalizado, todo el tiempo): Resumen y ficha del cliente usan `?dias=` (macro `range_nav` en `_range.html`, `pick_range()` en app.py; los enlaces viejos `?p=` y `?desde/hasta` siguen valiendo).
  - Anuncios: el selector de periodo no se abría (solo se activaba dentro de una gráfica). Arreglado en `pnRange()` de app.js para cualquier `[data-range-nav]`; el calendario se abre pegado a su botón.
  - Anuncios: fuera la tarjeta «Meta Ads: leer los anuncios solo» (solo sale para elegir la cuenta publicitaria justo al conectar).
  - Ficha del cliente: la gráfica deja elegir qué ver (Visitas, Me gusta, Comentarios, Compartidos), además de Diario/Acumulado (macro `multi` en `_pn_charts.html`).
  - Ficha del cliente, «Clics de cada cuenta»: cada cuenta tiene un enlace neutro para su bio que cuenta clics (y personas) y lleva a la web que se elija para ese cliente (campo opcional; vacío = la landing), con `utm_source/utm_content` de la red y la cuenta. Modelo nuevo `AccountClick`, columnas `Campaign.go_url` y `CampaignAccount.go_code`. Las vistas previas de redes y apps de mensajes no cuentan.
  - Dominio neutro: con la variable `GO_DOMAIN` en Railway (p. ej. `enlace.xyz`), los enlaces pasan a `https://<dominio>/<código>`; hasta entonces usan esta web (`/go/<código>`), que sigue funcionando después.
- Comprobado: Resumen, ficha y Anuncios en PC (1366) y móvil (375), periodo que recarga bien, métricas, enlaces (redirección y clics en las pruebas). Pruebas nuevas en `test_account_links_and_period_picker`.
  - Equipo: columna «Última conexión» (En línea / hace X / Nunca).
  - Anuncios: el Embudo es un embudo dibujado (tramos que se estrechan, cifra y nombre dentro y, a la derecha, qué parte pasa del paso anterior); también en la página de cada campaña. Macro `funnel_shape` en `_adsfmt.html`.
  - Anuncios: cada campaña tiene su enlace corto propio (las que llegan de Meta sin él lo reciben solas, `ensure_ad_links()`), con botón para copiarlo y ponerlo como URL del anuncio en Meta. Meta solo cuenta clics; con el enlace se ven visitas, reservas y clientes de cada anuncio.
- Pendiente: comprar el dominio neutro, apuntarlo a Railway y poner `GO_DOMAIN`.

### 20 dic 2026, 13:20 · Claude Code
- Panel de prueba (Mustapha):
  - Reservas: fuera la tarjeta «Reservas por plan / Reservas por botón» (`leads.html`, solo en el panel de prueba; el de siempre la sigue teniendo).
  - Menos espacio entre el título de cada página y lo de debajo: 16 px en todas (antes 36–42), también en la ficha del cliente (`.cn-head`).

### 20 dic 2026, 13:00 · Claude Code
- Panel de prueba (Mustapha): la sombra de los botones azules pasa de azul a negra suave (`panel-pro.css`, regla de `.btn.accent`). El borde fino del botón sigue azul.

### 20 dic 2026, 12:40 · Claude Code
- Panel de prueba (Mustapha: «cambia todo lo que falta»):
  - Botones con la letra de la web: Inter 500 sin espaciado extra (antes 600).
  - Desplegables cortos (hasta 6 opciones de texto corto) pasan a botones en fila como los del Horario (`.pn-selchips`, el `<select>` sigue oculto y se envía igual). Los largos (clientes, ajustes técnicos) quedan como menú, con el estilo del menú de clientes.
  - La raya que se desliza también va en `.an-tg` y `.sortbar`.
  - «Visitas» también en Ajustes (textos, salud y avisos, con `_visitas()` solo para lo que se enseña). Quedan con «vistas» los textos para copiar en las solicitudes de las APIs (`_api_guide.html`).
- Toda la web (con su sí): la descripción al compartir un enlace dice «visitas» (`_head.html`).
- Nota: toda la web ya usa una sola fuente, Inter; lo que cambia de un sitio a otro es el grosor.

### 20 dic 2026, 12:00 · Claude Code
- Informe del cliente (`/informe/<token>`, web real, con el sí expreso de Mustapha): «vistas» pasa a «visitas» en todo el texto visible, también en la gráfica (`data-visitas` en `_analytics.html`, `nombreMetrica()` en app.js) y en la audiencia. Las demás páginas que usan `_analytics.html` / `_audience.html` no cambian. Queda con «vistas» la descripción general de la web en `<head>` (la que se ve al compartir un enlace), que es para clippers.

### 20 dic 2026, 11:30 · Claude Code
- Panel de prueba (Mustapha):
  - «Vistas» pasa a «Visitas» en todo el panel de prueba (Resumen, Clientes, ficha, Cuentas, Informes, gráficas y avisos de la gráfica; estado «Sin visitas»). El panel de siempre y el informe del cliente siguen con «vistas».
  - Animaciones de deslizamiento: la raya azul de las pestañas se desliza a la pestaña pulsada (todas las `.seg` del panel); el fondo blanco de Diario/Acumulado se desliza; en las gráficas de línea, la línea vertical y el punto se deslizan de un día a otro al mover el ratón. Respetan «reducir movimiento».

### 20 dic 2026, 11:00 · Claude Code
- Panel de prueba (Mustapha: «tampoco tan alto»): gráficas de ancho completo a 280 px de alto (antes 340). Solo CSS.

### 20 dic 2026, 10:50 · Claude Code
- Panel de prueba (Mustapha): gráficas de ancho completo (Resumen y ficha) más altas (340 px; 240 en móvil) y más aire entre la cifra de vistas y la gráfica. Solo CSS.

### 20 dic 2026, 10:30 · Claude Code
- Panel de prueba (Mustapha):
  - Todas las páginas: cabecera igual (título a la izquierda, botones a la derecha, a la misma altura; `ui.head` con `panel_nuevo()`, ahora global de Jinja). Títulos como en la barra: Clientes, Reservas, Ajustes. Todo más compacto para portátil.
  - Botones azules con la misma letra, alto y forma.
  - Gráficas de vistas (Resumen y ficha): cifra grande arriba a la izquierda, sin texto de periodo, y botón Diario / Acumulado (`pc.modes`).
  - Ficha: donut de sexo grande y centrado con la leyenda abajo; datos de cada red en casillas.
  - Horario de llamadas (Reservas): ventana nueva por filas, con botones en vez de desplegables y Cancelar / Guardar.
  - Nuevo cliente: foto en cuadrado suave, sin «(obligatoria)», y el personalizado en una línea fina.
  - Clientes: iconos de redes en círculos blancos con borde fino, montados.
  - Arreglado: en móvil la ficha del cliente se salía de ancho por las pestañas de periodo.

### 20 dic 2026, 09:30 · Claude Code
- Panel de prueba (Mustapha):
  - Cuentas: redes, menú de clientes, buscador y «Añadir cuenta» en una sola fila arriba, sin huecos. El desplegable de clientes ahora es un menú propio (`details.pn-dd`) con la foto o inicial de cada cliente.
  - Cabeceras de tabla y listas sin mayúsculas ni espacio entre letras (13px normal).
  - Clientes: columnas fijas para que la cabecera cuadre con las filas; iconos de redes más pequeños y solapados.
  - Arreglado el test `test_new_plan_with_api_networks_connects_after_creating`, que se quedó rojo en el commit anterior: «Nuevo cliente» del panel de prueba ya no pide cuentas.

### 20 dic 2026, 08:45 · Claude Code
- Panel de prueba (Mustapha):
  - Las gráficas (Resumen y ficha del cliente) enseñan arriba el número completo («8.163.589 vistas»), como la web de antes.
  - «Personalizado» en la ficha del cliente abre el calendario de antes (`selectorFechas`, se tocan dos días) y recarga con `?desde=&hasta=`.
  - «Nuevo cliente» solo con lo básico: foto obligatoria (círculo con cámara), cliente, nombre del plan y tipo de plan. Tipos de la landing (Para empezar 12 cuentas/360 vídeos al mes, Recomendado 24/720, Máximo alcance 48/1.440) o Personalizado (cuentas × vídeos al día × 30, se calcula solo). Se guarda en el nombre del plan (`dist_create_new()`, `DIST_PLAN_TYPES`). Las cuentas se añaden después desde la ficha. El panel de siempre no cambia.

### 20 dic 2026, 08:00 · Claude Code
- Panel de prueba: la página Clientes pasa de tarjetas a lista (Mustapha eligió la opción B): una fila por cliente con su logo o iniciales, redes, cuentas, vídeos y vistas de 30 días, cambio frente al mes anterior, mini gráfica de vistas por día (media de 3 días, `ag_plan_sparks()` en app.py) y estado (Va bien / Atención / Revisar, como en Cuentas). En móvil cada cliente sale como ficha. El panel de siempre sigue con las tarjetas. Muestras en `muestras-dashboards/clipprofit/clientes-*.png`.

### 20 dic 2026, 07:30 · Claude Code
- Panel de prueba: barra lateral nueva (Mustapha eligió la opción 10, con Hostinger de referencia): blanca, con iconos, letra de 15 px, títulos de grupo sin mayúsculas y la sección activa en pastilla gris. El fondo de la página no cambia y los números de aviso siguen en rojo suave (no azul, lo pidió él). Solo CSS en `static/panel-pro.css` (bloque «20 dic (5)»). Muestras en su carpeta `muestras-dashboards/clipprofit/barra-*.png`.

### 20 dic 2026, 07:00 · Claude Code
- Panel de prueba (Mustapha): en la ficha del cliente, arriba se elige el periodo (Últimos 30 días, 7 días, Desde siempre y Personalizado, que abre una ventana con fechas; `?p=` o `?desde=&hasta=`, `dist_period()` en app.py). Las cifras y la gráfica son del periodo. «Copiar informe», «Ver informe» y «Ajustes del plan» van al final, en la tarjeta «Informe del cliente».
- Cuentas: desplegable para ver todos los clientes o solo uno (`?cliente=`).
- Gráficas de línea curvas (sin picos de sierra; la curva no se pasa de los puntos).
- Ajustes, solo en el panel de prueba: se esconde lo de la web antigua (pestañas Vídeos/Bunny y Pagos/Whop, demos y datos de clippers, usuarios de prueba y «Empezar de cero»). No se ha borrado código, APIs ni datos; el panel de siempre sigue igual.

### 20 dic 2026, 06:15 · Claude Code
- Panel de prueba (Mustapha, con capturas): fuera la etiqueta «Estimación» de Audiencia; en el anillo de sexo, «Hombres» pequeño y pegado al número, centrado; los porcentajes de cambio (+7 %, −3 %…) en negrita.
- **Sin desplegables**: en el panel de prueba, cada tarjeta plegable (`<details class="card">`: Ajustes del plan, Nuevo cliente, Añadir cuentas, Horario de llamadas, Nueva campaña, Importar archivo, Meta Ads, Cuánto vale un cliente…) pasa a ser un botón que abre una ventana. Lo hace `static/app.js` (bloque «Panel de prueba… pnDialogs») solo con `body.pn-pro`; el botón va a la cabecera si la tarjeta estaba arriba, o a `data-pn-btn-in` (Ajustes del plan va junto a «Copiar informe»). Crear algo (Nuevo/Añadir) = botón azul. Si la tarjeta venía abierta (página vacía) se queda abierta en la página. El panel de siempre no cambia.
- Cuentas: en vez del icono de la red, la foto de perfil de la cuenta (o su inicial) con la red en pequeño.

### 20 dic 2026, 05:45 · Claude Code
- Panel de prueba: los selectores (periodo, pestañas de red, filtros) pasan a **subrayado azul sin caja** (Mustapha eligió la opción 1 de 6 maquetas; se oculta la píldora animada `.has-pill .pill`). En el Resumen se quitan «Recargar datos de ejemplo» y «Nuevo cliente»: solo queda el periodo, a la derecha. Los clientes se siguen creando desde «Clientes».

### 20 dic 2026, 05:15 · Claude Code
- Panel de prueba (Mustapha, con capturas): el cambio de las cifras ya no va en un círculo de color, solo el texto en verde o rojo; las gráficas de vistas por día del Resumen y de la ficha del plan pasan a **línea con relleno suave** (macro `admin/_pn_charts.html`, aviso al pasar el ratón como antes). Anuncios y Tráfico siguen en barras, para variar de tipo.
- Ficha del plan: audiencia como su referencia (anillo de sexo con leyenda, barras de edad y de países) y debajo **«Por red»**: cada red con sus vistas, % del total, reparto hombres/mujeres, edad y país principales, vídeos y cuentas (`aud_by` en `admin_dist`, solo con `panel_nuevo()`).
- Pendiente: Mustapha pide una sección nueva «Equipo»; falta que diga qué debe tener.

### 20 dic 2026, 04:30 · Claude Code
- Panel de prueba reestructurado (Mustapha: «quiero estructurarla mejor y eliminar la sección de avisos… solo una gráfica en el inicio de visitas»; «no pongas la descripción de demográficas»). Solo con `panel_nuevo()`; el panel de siempre, el informe del cliente y las campañas no cambian.
- Fuera «Avisos»: sale del menú y del Resumen; `/admin/avisos-clientes` lleva a Cuentas (el estado de cada cuenta sigue allí). Anuncios tampoco tiene ya el cuadro de avisos.
- Resumen nuevo (`admin/ag_home.html`): título con periodo, 4 cifras, **una sola gráfica** «Vistas por día» (sin pestañas Captación / Por cliente), tabla de clientes con su cambio y bloque de captación.
- Ficha del plan (`admin/_pn_plan.html`, solo en el de prueba): 4 cifras en una fila (vistas, 30 días, engagement, cuentas activas), una sola gráfica de vistas por día sin «Me gusta / Comentarios / Acumulado», reparto por red sin pestañas y audiencia con barras de país, edad y sexo, **sin anillo y sin la frase «Quién ve los clips»**.
- Anuncios: una gráfica «Gasto por día» sin pestañas; Embudo y Mejor campaña juntos debajo. Tráfico: se ocultan las pestañas de métrica de la gráfica (queda visitantes por día).
- Tests: `test_agency_panel_with_demo_data` comprueba lo de arriba.

### 20 dic 2026, 03:30 · Claude Code
- Panel de prueba con acabado nuevo (Mustapha: «quiero que solo se aplique en el panel de prueba… en toda la página»; diseño hecho antes como maquetas en `videos ia/muestras-dashboards/clipprofit/`). Hoja aparte `static/panel-pro.css`, que solo se carga con `panel_nuevo()` (y clase `pn-pro` en el cuerpo): el panel de siempre y lo que ven Felipe, los demás admins y los clippers no cambia.
- Qué cambia en sus 9 pantallas: tarjetas con sombra suave en vez de borde y esquinas de 18 px; fuera iconos de adorno (menú, cifras, cabeceras) y los minigráficos de las cifras; cifras grandes con la etiqueta arriba; sin botones negros (opción activa = píldora blanca sobre gris; botón principal azul `#3566f0`; la acción repetida en cada fila, blanca); botones de 40 px; cabeceras de tabla en mayúsculas pequeñas; etiquetas de estado redondas; números de ancho fijo. En móvil las etiquetas de las cifras pueden ir en dos líneas.
- Ojo: va contra las reglas del panel de siempre (botones en negro). Es a propósito y solo en el de prueba; si Mustapha lo quiere en el de siempre, hay que pedírselo antes.
- Test: `test_premium_look_only_in_the_test_panel`.

### 20 dic 2026, 03:10 · chat
- El mismo vídeo puede estar en varios planes de distribución (Mustapha: «permite que haya el mismo vídeo en 2 planes»). Antes `video_key` único hacía que el plan (2) de Fixcal no recibiera los vídeos ya guardados en el plan (1). Ahora, en un plan, la primera copia usa «red:id» y las demás «red:id#<plan>»; `vid_of(key)` saca el id (sustituye a todos los `split(":", 1)`). Las campañas que pagan siguen igual (un vídeo, una sola vez). Lectura con Apify sin repetir URLs; audiencia por vídeo a todas las copias.
- Cuentas con API ya conectadas: una sola vez (ajuste `dist_api_backfill_20dic`, en el reloj interno) `dist_api_backfill_all` trae sus vídeos de los últimos 30 días.
- Preparado y APAGADO (`DIST_SCAN_NEW=1` en Railway lo enciende; gasta Apify en Instagram/Facebook): leer al momento los 30 días de las cuentas normales nuevas de un plan (`dist_scan_after`, `discover_clips(acc_ids=, floor_days=)`).
- Tests: `test_same_video_can_be_in_two_plans_but_not_in_two_campaigns`, `test_new_plan_account_reads_last_30_days_right_away`.

### 19 dic 2026, 15:15 · chat
- Cuentas de un plan con su nombre (Mustapha: «no se pone el nombre»; las páginas de Facebook salían como @1548603581666357; aprobó subirlo): nueva columna `CampaignAccount.display_name`, se rellena al conectar con API (nombre que da la red, también la foto), en `dist_api_import` y, para las ya conectadas, en la lectura de la noche. El plan y Cuentas enseñan el nombre en vez de «@número».

### 19 dic 2026, 15:05 · chat
- Planes «Solo lo veo yo» (Mustapha: plan de prueba que no se vea en el panel de admin): casilla al crear un plan, solo para el técnico (`is_tech`); guarda `Campaign.private_to`. Ese plan no sale a nadie más: lista de Distribución, ficha (404), buscador, Cuentas/Informes/Resumen del panel de prueba (`dist_visible`, `dist_plans_q`) y conectar cuentas. En la tarjeta pone «Solo tú». La lectura nocturna lo lee igual.
- Test: `test_private_plan_only_visible_to_its_creator`.

### 19 dic 2026, 14:35 · chat
- Conectar Facebook o Instagram con un perfil conecta TODAS sus páginas (o todos los Instagram profesionales unidos a ellas), no solo la primera (Mustapha: «que todas las páginas vinculadas a ese perfil se conecten»). `official.exchange_code` devuelve la primera y las demás en `extra`; `_ig_from_pages` devuelve la lista. `api_callback` guarda un permiso por cuenta (`_store_api_token`) y, en un plan de distribución, las añade todas y trae los 30 días de cada una. En Ajustes del clipper también verifica cada una. Panel de siempre y de prueba.
- Test: `test_connecting_facebook_adds_every_page_of_the_profile`.

### 19 dic 2026, 13:40 · chat
- App de Meta: el cliente (Facebook «Felipe Sanchez», axel.brito.3344) invitado como Evaluador a petición de Mustapha; invitación pendiente de aceptar en developers.facebook.com/requests. Anotado en CLAUDE.md.

### 19 dic 2026, 12:40 · chat
- Limpieza de restos (Mustapha: «limpia todos los restos»): `purge_dist_orphans` borra los vídeos de planes de distribución cuya cuenta ya no está en el plan (con sus `ViewSnapshot` y `AudienceStat`). Se ejecuta UNA vez sola en el reloj interno (ajuste `dist_orphans_19dic`), deja apunte en Actividad («distribucion_restos_borrados») y en el registro.
- Test: `test_purge_dist_orphans_keeps_videos_of_current_accounts`.

### 19 dic 2026, 12:30 · chat
- Quitar una cuenta de un plan de distribución borra también sus vídeos y sus vistas (Mustapha: «quiero que se quiten las visitas, hazlo en la web original también»): `admin_dist` acción `quitar` borra los `Submission` del plan con esa red y ese autor, con sus `ViewSnapshot` y `AudienceStat`; el aviso de confirmar lo dice («No se puede deshacer»). Panel de siempre y de prueba.
- Test: `test_removing_plan_account_deletes_its_videos`.

### 19 dic 2026, 12:05 · chat
- Al conectar con API una cuenta de un plan de distribución (Mustapha: «al conectar cada cuenta por api… sacar la información de los últimos 30 días»; aprobó subirlo: «sí, sube el cambio»), se traen en segundo plano todos sus vídeos de los últimos 30 días (`DIST_IMPORT_DAYS`) con sus cifras y la audiencia de la cuenta: `dist_api_import` (hilo `dist_import_start`) → `official.videos(..., since=)` → `_ingest(..., since_floor=)` → `save_audience`. Gratis (sin Apify). Fallos en Errores (tipo tarea).
- `official.videos` acepta `since`: pide páginas (YouTube `pageToken`, TikTok `cursor`, Instagram y Facebook `paging.next`) hasta pasar la fecha, como mucho `SINCE_MAX` (300) vídeos. Sin `since` sigue igual (una página).
- Tests: `test_official_videos_since_pages_until_the_date` y ampliado `test_plan_account_connected_with_api`.

### 19 dic 2026, 10:50 · chat
- Cuentas «con API» también en el panel de siempre (Mustapha lo pidió y aprobó subirlo: «en el panel de admin agregar por api», «sí, súbelo»): en Distribución, al crear un plan y con el «+» de la tarjeta «Top», cada red sale dos veces («TikTok» y «TikTok · con API»…). Quitada la condición `panel_nuevo()` en `dist.html`, `dists.html` y `admin_dists`.
- Panel de prueba → Cuentas: «Añadir cuenta» abre un recuadro (elegir cliente + cuentas normales o «con API»; POST a `admin_ag_accounts`, que añade las normales y lleva a conectar la primera red con API).
- Tests: `test_accounts_page_adds_normal_and_api_accounts` y actualizados los dos de «con API».

### 19 dic 2026, 09:45 · chat
- Meta Ads: probada la conexión con la cuenta de Mustapha (funciona; su cuenta publicitaria no tiene campañas) y desconectada después, porque no es la del cliente. Apuntado en `CLAUDE.md` → Pendiente: usar un usuario del sistema de Meta con permiso que no caduca (`META_ADS_TOKEN`) con la cuenta publicitaria del cliente.

### 19 dic 2026, 09:30 · chat
- Anuncios «al siguiente nivel» (solo panel de prueba; Mustapha: «haz todo»). Gasto por día (tabla `AdDay`: gasto, impresiones, clics, fuente mano/archivo/meta; `AdCampaign.spend` queda solo para campañas antiguas sin días), presupuesto al mes (`budget_month`), y `CampaignLead.visit_id` (la reserva guarda su visita de la landing: así se sabe qué anuncio trajo cada cliente). `ads_stats(start, end)` da por campaña y total: gasto, impresiones, clics, CTR, CPC, CPM, visitas, reservas, coste por reserva, clientes cerrados, coste por cliente, ingresos y ROAS (con el ajuste `ads_client_value`, «Cuánto vale un cliente»), la serie diaria y el embudo. Pantalla `/admin/anuncios`: periodo (`?dias=`), cuatro cifras con minigráfica, franja de métricas, gráfica con pestañas (gasto y reservas, clics y visitas, coste por reserva, por campaña), embudo, avisos (`ads_alerts`: presupuesto al 85/100 %, coste por reserva ×1,5, gasto sin reservas), mejor campaña y tabla ordenable (`?orden=`). Página de cada campaña `/admin/anuncios/<id>` (`ag_ad.html`): lo mismo para ella, día a día editable y ajustes. Importar el CSV de Meta/TikTok/Google Ads (`parse_ads_file`, columnas en español o inglés; empareja por nombre o «Nombre en el administrador de anuncios», crea las que faltan). Conectar Meta Ads con la app de Facebook (`ads_read`, `business_management`; `/admin/anuncios/meta/conectar` → `/vuelta`, ajuste `meta_ads` con el permiso cifrado, 60 días) y lectura de insights por campaña y día (`meta_ads_sync`, también cada noche tras la lectura diaria). Piezas de gráfica compartidas en `admin/_v2c.html` y formatos en `admin/_adsfmt.html`. Tests nuevos.

### 19 dic 2026, 03:40 · chat (resumen de los cambios de esta noche; no se habían apuntado aquí)
- Crear cliente (plan de distribución), solo panel de prueba: cada red también «con API». La fila dice «Se conecta al crear el cliente» (`data-api="nuevo"`, campo `api_nets`); al crear lleva a conectar la primera y el resto sale en el plan como «Falta conectar con la API» (`?conectar=`, `pending_api`).
- Plan de distribución, solo panel de prueba: al añadir cuentas cada red sale «normal» (se escribe el @) y «· con API» (botón «Conectar …»; al volver entra en el plan, rama `DIST_STATUS` en `api_callback`). Ahí el desplegable de la red es el de la web (`.dd`). Lo activa `data-api` en `dist.html` con `panel_nuevo()`.
- Menú de la izquierda del panel (los dos paneles): ya no vuelve arriba al cambiar de sección (`turbo:before-render` guarda la posición, `turbo:render` la repone).
- Panel de prueba cerrado para los demás: Cuentas, Avisos de clientes, Informes y Anuncios llevan `test_panel_only` (404 sin el panel de prueba).
- Instagram se conecta entrando con Facebook (las apps de Meta nuevas no tienen «inicio de sesión con Instagram»): sin `INSTAGRAM_APP_ID` usa la app de Facebook (`ig_via_fb`, `IG_FB_SCOPES`, permiso `fbig:<id>:<permiso de página>`). Probado de verdad: @urus_growth (página «ClipsNetwork») con vídeos, cifras y audiencia; página de Facebook conectada. Arreglos: cifras de la cuenta de Instagram en «Ver tus vídeos», sexo F/M/U traducido (`IG_GENDER`), mensaje claro si falta página. En Meta: permisos `instagram_basic` e `instagram_manage_insights` y vuelta `/conectar/instagram/vuelta` añadidos; `FACEBOOK_APP_ID`/`SECRET` en Railway (la clave secreta quedó escrita en el chat: conviene cambiarla). En la app de Meta solo tiene papel Mustapha («Felipe Sanchez» es su cuenta); invitación de evaluador pendiente para su otra cuenta (no le llegó el SMS).
- TikTok: la web usa ya las claves del Sandbox (máx. 10 cuentas como usuarios de prueba); Mustapha espera la aprobación de la app para más.
- Panel de prueba con el estilo del panel de siempre (`agency_home_data(period)`, `AG_PERIODS`, Resumen con piezas `v2-*`, listas `table-card` + `rt m-line`).

### 18 dic 2026, 14:50 · chat
- Panel de prueba: a veces saltaba al panel de siempre al pulsar una sección. Causa: el interruptor iba en la cookie de sesión y una petición que ya estaba en marcha (avisos cada 20 s, páginas precargadas) volvía a escribir la sesión vieja. Ahora se guarda en la base de datos por usuario (ajuste `panel_prueba:<id>`). Solo afecta al técnico.

### 18 dic 2026, 14:35 · chat
- Regla nueva de Mustapha: desde ahora los cambios van solo al panel de prueba (panel nuevo, `panel_nuevo()`); el panel original no se toca salvo que él lo pida. Apuntado en `CLAUDE.md`.

### 18 dic 2026, 14:20 · chat
- Panel nuevo de la agencia ya en `main`, pero escondido: en la web real solo lo ve el técnico al pulsar en su perfil «Panel de prueba» (junto a «Panel de admin»; `admin_panel_test`, `session["panel_prueba"]`, `panel_nuevo()`); «Volver al panel de siempre» al final del menú lo apaga. Los demás admins y Felipe siguen viendo el panel de siempre (menú, Resumen e inicio sin cambios). Las pantallas nuevas (`admin_ag_*`) están en `TECH_ENDPOINTS`. En la web real usa los datos de verdad: nunca carga los de ejemplo (solo con `STAGING=1`). En la web de pruebas el panel nuevo sale siempre.

### 18 dic 2026, 13:40 · chat (rama panel-nuevo)
- Panel nuevo de la agencia (Felipe deja las campañas con clippers de fuera). Menú: Resumen · Clientes (Clientes = planes de distribución, Cuentas, Avisos, Informes) · Captación (Reservas = Creadores interesados, Tráfico de la landing, Anuncios) · Sistema (Ajustes = Panel técnico). Lo de clippers sale del menú (el código sigue). `/` lleva al panel. Pantallas nuevas `admin/ag_*.html` (estilos `.ag-*`, piezas en `admin/_ag.html`); lógica en «panel nuevo de la agencia» de `app.py` (`ag_account_rows`, `ag_alerts`, `ag_client_rows`, `agency_home_data`). Avisos: cuenta sin publicar 3 días o más; «sin vistas» si la media por vídeo de 3–9 días es menos del 40 % de la de 10–16 días. Anuncios: tabla `AdCampaign` (gasto a mano, visitas y reservas por su enlace corto). Datos de ejemplo `load_agency_demo` (5 clientes, 14 cuentas, 60 días de vídeos, tráfico, reservas y anuncios): se cargan solos la primera vez en la web de pruebas y con «Volver a cargar los datos» en el Resumen. Las pruebas del Resumen y el menú de antes se saltan en esta rama (`tests/conftest.py`).
### 18 dic 2026, 13:45 · chat
- Aviso: el panel nuevo de la agencia (clientes y captación, sin la parte de clippers) se está haciendo en la rama `panel-nuevo` y se ve en la web de pruebas. No se pasa a `main` hasta que Mustapha lo diga. Detalle en el `CAMBIOS.md` de esa rama.

### 18 dic 2026, 12:45 · chat
- Web de pruebas sin pantalla de entrar (Mustapha: «abrir el enlace y ya, directo al panel»): con `STAGING=1`, quien abre la web entra como el primer correo de `ADMIN_EMAIL` y `/`, `/login` y `/pruebas` llevan a `/admin` (`_staging_auto_admin`). La pastilla «Web de pruebas» sale también en la portada y las páginas sueltas.

### 18 dic 2026, 12:20 · chat
- Web de pruebas en marcha (proyecto aparte de Railway «splendid-healing», rama `panel-nuevo`, dirección `web-production-385c4047.up.railway.app`). Arreglos para que arranque: los procesos preparan una base de datos nueva de uno en uno (candado de Postgres al arrancar) y, con `STAGING=1`, una `BASE_URL` de Railway ya no se cambia por app.clipprofit.es (la mandaba a la web real).

### 18 dic 2026, 11:00 · chat
- Web de pruebas (Mustapha: «modificarla para mí hasta tenerlo todo listo»): rama `panel-nuevo` para el panel nuevo de Felipe (gestión de clientes y captación), que NO se pasa a `main` hasta que Mustapha lo diga. Modo `STAGING=1` para una segunda web en Railway: quita al arrancar las claves de Apify, Whop, correo, Bunny, avisos y WhatsApp; entrar sin Google con `DEV_LOGIN=1` + `DEV_LOGIN_KEY` (12+ letras); no arranca sobre una base de datos con usuarios que no esté marcada como de pruebas (`staging_db_guard`); pastilla naranja «Web de pruebas» abajo a la izquierda. Maqueta del panel nuevo: artifact «ClipProfit Hispano · maqueta del panel».

### 18 dic 2026, 08:30 · chat
- Enlaces cortos (Felipe: «clipprofit.es/ig»): en Tráfico de la landing cada enlace se enseña y se copia como clipprofit.es/<final> (antes app.clipprofit.es/l/<final>). En la landing (Hostinger) un `.htaccess` manda los finales que no son archivo ni página a `/l/<final>`, que cuenta el clic y vuelve a la portada. Finales de páginas de la landing bloqueados (`SHORT_LINK_RESERVED`). Falta: que Mustapha suba el `.htaccess`.

### 15 dic 2026, 03:40 · chat
- Tráfico de la landing: pasar de la portada a agendar.html ya no cuenta como una visita nueva «Directo». `cp.js` lleva el número de la visita en el enlace (`?cpv=`, se quita de la barra al llegar) y el servidor sigue la misma visita; así el clic, la apertura del calendario y la reserva quedan juntos y con su red de origen. `/cp.js` se guarda 5 min en el navegador (antes 1 h).

### 15 dic 2026, 03:25 · chat
- Tráfico de la landing: «Abrieron el calendario» cuenta también cada vez que la landing abre `/reservar` (por la página de procedencia, `note_calendar_open`, evento `calendario`), aunque esa página no tenga `cp.js`. «Abrieron el calendario y no reservaron» sale de esa cifra menos las reservas reales.

### 15 dic 2026 · chat
- Tráfico de la landing: dos reservas reales y el embudo seguía en 0. Ahora (1) `cp.js` le pasa a la ventana de `/reservar` el número de la visita (`clipprofit-visita`) y la reserva marca esa visita como «Reservaron» en el servidor (campo `visita`), sin depender del aviso final; (2) «Reservaron» y «Abrieron el calendario» nunca enseñan menos que las reservas reales del periodo.

### 12 dic 2026, 21:00 · chat
- **Panel técnico → «Probar yt-dlp en cada red»**: una cuenta por red (TikTok, YouTube, Instagram, Facebook) y un botón. Prueba todas a la vez en segundo plano y enseña por red: si da visitas (Sí/No/Error), vídeos encontrados, cuántos traen visitas en el listado, las vistas de los dos primeros leídos uno a uno, el tiempo y el detalle de cada vídeo comparado con lo guardado. No gasta Apify. La prueba antigua queda plegada debajo.

### 12 dic 2026, 20:50 · chat
- Arreglado: en Tráfico de la landing el calendario de fechas se abría fuera de la pantalla (abajo a la derecha) y parecía que no hacía nada. Ahora sale debajo de su botón (`.tf-bar .rg`). Los colores nuevos de esa página están en la rama `color-trafico`, sin publicar hasta que Mustapha diga.

### 12 dic 2026, 20:40 · chat
- Tráfico de la landing: «100 %» ya no se parte en dos líneas en «Quién entra» (ni en el resto de cifras de esa página).

### 12 dic 2026, 20:35 · chat
- **Tráfico de la landing, diseño nuevo** (Mustapha: «se puede ver mucho más bonito», aprobado con capturas): cifras de arriba en tarjetas con icono (personas turquesa, reservas morado), «en la página ahora» en pastilla con punto que late, cada bloque con icono y frase, redes con su icono y color, embudo numerado con lo que se pierde en cada paso y aviso naranja de calendarios sin terminar, «Quién entra» en tres tarjetas (lo más usado en grande, barra de reparto y filas con visitas y %; frase resumen que se escribe sola) y mapa de horas en turquesa con leyenda. En el móvil, cifras de dos en dos con el icono al lado y «Quién entra» con 4 filas por tarjeta.

### 12 dic 2026, 20:20 · chat
- Tráfico de la landing: el bloque de enlaces se titula «Crea un enlace y mira cuántos clics recibe» (Mustapha). El contador ya funciona en la web real (primera visita apuntada).

### 12 dic 2026, 19:55 · chat
- **Tráfico de la landing → «Por red»**: visitas exactas de cada red (Instagram, TikTok, YouTube, Facebook, Google, WhatsApp…, «Otras webs» y «Directo»), con %, tiempo medio, clics en botones, reservas y conversión. Los enlaces con contador llevan su red y suman en ella. «De dónde vienen» pasa a «De dónde vienen, en detalle».

### 12 dic 2026, 19:00 · chat
- **Tráfico de la landing** (panel → Campañas → «Tráfico de la landing»): visitantes, visitas, tiempo medio, se van sin hacer nada, reservas y conversión; gráfica por día; embudo del enlace a la reserva; enlaces con contador (`/l/<slug>`); de dónde vienen; botones; planes; hasta dónde bajan; secciones; dispositivo, país y navegador; mapa de días y horas; en directo. Sin cookies ni IP. Para que cuente hay que pegar en la landing `<script src="https://app.clipprofit.es/cp.js" defer></script>`. Privacidad actualizada (12 dic).

### 12 dic 2026, 18:00 · chat
- **Los clips de más de 30 días dejan de leerse** (Mustapha). Se quedan con las vistas que tenían. Vale para campañas y planes de distribución. Un clip viejo que nunca se ha leído se lee una vez. `READ_STOP_DAYS` en app.py.

### 12 dic 2026, 17:45 · chat
- Mustapha confirma en la web real que YouTube ya cuenta las vistas con yt-dlp (gratis). Falta comprobar TikTok.

### 12 dic 2026 · chat
- **Lectura de vistas más espaciada para gastar menos Apify.**
- Clips: menos de 3 días, en cada lectura; de 3 a 7 días, cada 2; hasta 30, cada 4; más de 30, una vez por semana. Si en la última lectura no subió nada, el doble de espera (máximo 14 días). Antes: a diario hasta los 14 días y luego cada 3.
- Perfiles de Instagram/Facebook (Apify): si la cuenta lleva 3 días sin publicar, se mira un día sí y otro no; y a cada perfil se le piden solo los clips que subió esa semana + 3 (entre 4 y 12; antes siempre 12).
- TikTok y YouTube siguen a diario con yt-dlp (gratis). Nada se pierde: las vistas se leen más tarde y el dinero se reparte igual.
- `read_every`, `READ_TIERS`, `scan_sizes`, `QUIET_AFTER` en app.py; tests nuevos.

### 9 dic 2026, 22:00 · chat
- **Lectura de vistas con yt-dlp antes que Apify (TikTok y YouTube):** además del listado del perfil (30 últimos vídeos), los clips que no salen en él se leen uno a uno con yt-dlp (`ytdlp_read_clips`, `viewcounter.ytdlp_video_stats`, hasta `YTDLP_SINGLE_MAX` = 1.500 al día, 6 a la vez). Solo los que yt-dlp no puede leer van a Apify. Si los 12 primeros fallan todos (yt-dlp bloqueado), para y el resto va a Apify como antes. Instagram y Facebook siguen con Apify.
- **Arreglado:** el interruptor «usar las cifras de yt-dlp» y el contador de fallos de yt-dlp compartían el mismo ajuste (`ytdlp_stats`) y se pisaban; el interruptor va ahora en `ytdlp_use_stats` (encendido por defecto).
- Sin probar en la web real (desde el chat no se llega a TikTok ni a YouTube). Probar con «Probar yt-dlp con una cuenta» y mirar al día siguiente en Panel técnico cuántas lecturas hizo Apify.

### 8 dic 2026, 18:10 · Claude Code
- **Pagos de la campaña: aviso «Cambió su Whop»** (Mustapha: «haz todos los que tú digas que sí o sí»; pendiente de `AUDITORIA.md`). Si un clipper cambia su Whop por otro, durante 14 días sale en naranja en «Comprobaciones» («Cambió su Whop hoy / hace 3 días: confirma con él que sigue siendo su cuenta») y queda apuntado en Actividad con el Whop de antes y el de ahora. Sigue marcado para pagar: es un aviso, no un bloqueo. Conectarlo por primera vez no avisa. Para los clippers no cambia nada.
- Quitados los 2 bloques apagados (`if False`) de opciones que ya no existen (fecha de inicio y «solo cuentas nuevas»). La web no cambia.
- **Repaso de seguridad y del código** (solo mirar): las 11 librerías con versión fija, sin fallos conocidos (OSV.dev); ninguna clave en el código ni en el historial; las 4 rutas nuevas desde el 24 nov comprueban bien quién entra. 256 pruebas en verde.
- **Pendiente, lo decide Mustapha:** cifrar la copia de cada noche (necesita una clave nueva en Railway que él guarde aparte), confirmación extra en pagos grandes, límites de intentos compartidos entre procesos, fijar la versión de yt-dlp, cerrar sesión con botón, `datetime.utcnow()` y partir `app.py`.
- Mis clips (repaso de diseño): la copia local hay que rehacerla sobre los cambios de móvil de hoy antes de que Mustapha elija. Sigue sin publicarse nada de eso.

### 8 dic 2026, 18:00 · chat
- **Móvil (solo ≤640 px):** Mis clips: la gráfica con la cifra y «Acumulado / Diario» en la misma línea y las métricas debajo, todo del mismo tamaño (como Whop); las pestañas de estado (Todos, Contando vistas…) pasan a un selector de pastilla blanca como los filtros (`#pn-misclips` en el selector `.msel`). Ganancias: textos de las tarjetas en pocas palabras («Se paga al cerrar», «Ver clips», «Desde siempre», «A tu Whop @…») y botón de Whop más pequeño. Formación: la línea del curso sin «capítulos» y sin partir «1 min». En el ordenador no cambia nada.

### 8 dic 2026, 17:40 · chat
- **Desplegables:** en el móvil ya no sale la lista del teléfono; sale la de la web (blanca, opciones en gris, la marcada con ✓), y si se sale por la derecha se alinea al borde. También en el Panel técnico (antes nativos). El selector de pestañas del móvil (`.msel`) sigue el mismo criterio de colores. Revisadas: Mis clips, Ajustes, Revisar clips, Avisos, Lanzar campaña.

### 8 dic 2026, 17:20 · chat
- **Móvil (solo ≤640 px):** Inicio con las dos tarjetas de arriba más bajas (solo etiqueta, título y botón); «Clips de la semana» con el mismo aspecto que «Clasificación» (foto, nombre, «ganado · vistas» y el puesto a la derecha, sin tabla); en Campañas ya no sale el carrusel de destacadas (ni se arranca). En el ordenador no cambia nada.

### 8 dic 2026, 01:15 · chat
- Meta: portfolio comercial «ClipProfit Hispano» creado (lo hizo Mustapha, desde la app → Instagram → «API setup with Unified login»). Sin comprobar aún que quedó conectado a la app. No se empezó la verificación de la empresa: hace falta antes la razón social exacta de Daxia, dirección, teléfono, web y un documento oficial (CIF, escritura o factura a su nombre). Siguiente día: comprobar la conexión portfolio-app, URI de vuelta de Instagram y sus claves; otro día, la verificación.

### 5 dic 2026, 01:00 · chat
- **Panel técnico → Vistas y clips → «Probar yt-dlp con una cuenta»:** ahora enseña una tabla con las vistas, me gusta y comentarios que trae yt-dlp de cada vídeo, cuántos vídeos traen visitas y, si la web ya tenía ese clip, sus vistas guardadas (de Apify o de la API) para compararlas («N de M cuadran»). No gasta Apify. Pendiente: que Mustapha lo pruebe en la web real con una cuenta de TikTok y una de YouTube.
- Meta: la cuenta de desarrollador se bloqueó por «actividad inusual» y Mustapha la confirmó; ya vuelve a entrar. Decidido: a partir de ahora en Meta los clics los hace Mustapha (Claude solo mira y guía) y pocos cambios al día. La cuenta de Facebook se llama «Felipe Sánchez»: si Meta pide documento, tiene que coincidir.

### 4 dic 2026, 12:35 · Claude Code
- **Taste y Playwright, instalados** en el proyecto (Mustapha: «mete todas las que hay en la imagen»). Taste, como plugin (`.claude/settings.json`); Playwright, como servidor MCP (`.mcp.json`): la primera vez, Claude Code pide permiso para usarlo. La web no cambia.
- **En marcha:** repaso de diseño de Mis clips con estas skills, en una copia local. No se publica nada hasta que Mustapha elija. Mejor no tocar Mis clips en el otro chat mientras tanto.

### 4 dic 2026, 12:10 · Claude Code
- **Skills de diseño nuevas** en `.claude/skills/` (Mustapha las vio en un vídeo): 13 de Emil Kowalski (animaciones y detalles de interfaz) e Impeccable (repasar y pulir el diseño). La web no cambia. Cómo usarlas: `CLAUDE.md` → Skills de diseño.
- **Taste, sin instalar:** 39 MB, ejecuta un programa al terminar cada respuesta y es para hacer páginas de empresa desde cero. (Instalada después: ver la entrada de arriba.)

### 4 dic 2026, 11:40 · Claude Code
- **Mis clips: selector de fechas con calendario**, el mismo de las gráficas de campaña. Sustituye al desplegable de periodo que había encima de las cifras: 7, 14 y 30 días, 3 y 6 meses, rango personalizado y todo el tiempo. Cambia la gráfica, las cuatro cifras y «Por plataforma»; la lista de clips de abajo no. Como antes, cuenta los clips enviados en esas fechas.
- Arreglado: al volver con «atrás» a una página con gráfica, sus botones no respondían (Mis clips, campañas e informe).
- Los tests ya se pueden pasar en el ordenador de Mustapha (en SQLite). Nada pendiente de este cambio.

### 4 dic 2026 · chat
- Mustapha instaló Claude Code en su ordenador (Windows, carpeta `Documents\nexorclips`). Los dos chats pueden cambiar código: seguir las reglas de arriba.
- `HISTORIAL-CHAT.md`: copia de la conversación del chat de claude.ai (resumen hasta el 3 dic y mensajes desde el 3 dic), con correos y claves tapados. Solo contexto: mandan `CLAUDE.md` y este archivo.
- Creado este registro y las reglas para trabajar con dos chats a la vez.
- Notas: las skills se instalan siempre dentro del proyecto (`.claude/skills/`) para que las vean el chat y Claude Code.

### 3 dic 2026 · chat
- **Meta (Instagram y Facebook), a medias.** App «ClipProfit Hispano» creada (identificador 4097390787061403) con los casos de uso de Instagram y de páginas, configuración básica guardada, permisos añadidos y dirección de vuelta de Facebook puesta. Falta: crear el portfolio comercial (Meta dijo «cuenta demasiado nueva, vuelve en una hora»), luego la parte de Instagram (dirección de vuelta y claves), subir el icono, verificar la empresa con los documentos de Daxia, pruebas y revisión. Detalle en `CLAUDE.md` → Pendiente.
- Pendiente de Mustapha: poner `FACEBOOK_APP_ID` y `FACEBOOK_APP_SECRET` en Railway.
- Desplegables de toda la web: opciones sin marcar en gris y la marcada sin negrita.
- Gráfica de campaña, plan e informe: selector de fechas (por defecto «Últimos 30 días»).
- Audiencia de demostración: «Estimación» discreto en lugar de la pastilla.
- Panel técnico: botones para actualizar las vistas de una sola red.
- Facebook: arreglado el lector de reels de Apify (antes no contaba vistas). Falta confirmar en la web real.

### 2 dic 2026 · chat
- Plan de distribución rediseñado (estadísticas primero, tarjeta «Top», «+» para añadir cuentas, «Ver todas»), logo del cliente, páginas de Facebook, vídeos de días anteriores y audiencia de demostración (estas dos solo en Panel técnico).
- «Por plataforma»: barra partida con un color por red, en toda la web.
- Informe del cliente: «Lo mejor de la campaña» solo con la portada.
- TikTok: app enviada a revisión. Ahora Railway tiene las claves del sandbox; cuando TikTok apruebe, cambiarlas por las de Production.
- Google: verificación de la marca enviada; esperando su correo.

### 1 dic 2026 · chat
- Móvil: listas en una línea, panel de admin compacto, pestañas de la campaña como selector.
- Añadir clips por enlace y casilla «Subida automática».
- Ajustes: «Ver tus vídeos» bajo cada red conectada.
- Páginas legales en tono formal.
