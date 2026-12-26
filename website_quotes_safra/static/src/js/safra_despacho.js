/* Matriz, Datos de despacho (filas 184-188, reunión 26-oct): bloque para
   todo el pedido en el cotizador y en el cargue masivo. «Recoge en fábrica»
   oculta país, ciudad, dirección y destinatario; la ciudad se elige de las
   del país (res.city). Las reglas (V_DESPACHO_DATOS) las revisa el servidor
   al finalizar.
   Safra (17-dic, campos de despacho): con lo que lleva el formulario, el
   servidor calcula el tipo de despacho, la fecha tentativa, la fecha máxima
   que puede pedir el cliente y el flete (/cotizador/ajax/despacho). */
(function () {
    'use strict';

    function rpc(url, params) {
        return fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params || {} }),
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (d.error) throw d.error;
            return d.result;
        });
    }

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }

    function syncRecoge(block) {
        var recoge = block.querySelector('[name="recoge_fabrica"]');
        var envio = block.querySelector('.safra-despacho-envio');
        if (envio) envio.classList.toggle('d-none', !!(recoge && recoge.checked));
    }

    function cargarCiudades(block) {
        var pais = block.querySelector('[name="despacho_country_id"]');
        var ciudad = block.querySelector('[name="despacho_city_id"]');
        if (!pais || !ciudad) return Promise.resolve();
        var quiere = ciudad.dataset.selected || ciudad.value || '';
        if (!pais.value) {
            ciudad.innerHTML = '<option value="">-- Seleccione uno --</option>';
            mostrarCiudad(block);
            return Promise.resolve();
        }
        var turno = (ciudad._turno || 0) + 1;
        ciudad._turno = turno;
        return rpc('/cotizador/ajax/ciudades', { country_id: pais.value }).then(function (lista) {
            if (ciudad._turno !== turno) return;
            ciudad.innerHTML = '<option value="">-- Seleccione uno --</option>' + (lista || []).map(function (c) {
                return '<option value="' + c.id + '">' + esc(c.name) + '</option>';
            }).join('');
            ciudad.value = quiere && ciudad.querySelector('option[value="' + quiere + '"]') ? quiere : '';
            delete ciudad.dataset.selected;
            mostrarCiudad(block);
        }).catch(function () { /* sin respuesta: la lista queda como estaba */ });
    }

    // Safra (17-dic, 1.8): un solo campo para la ciudad. Al escribir el
    // nombre o el departamento se listan las coincidencias; la elegida queda
    // en la lista oculta despacho_city_id, que es la que viaja al servidor.
    var MAX_OPCIONES = 50;
    function normaliza(t) {
        return String(t || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    }
    function partesCiudad(block) {
        return {
            texto: block.querySelector('.safra-ciudad-buscar'),
            lista: block.querySelector('.safra-ciudad-opciones'),
            ciudad: block.querySelector('[name="despacho_city_id"]'),
        };
    }
    function etiquetaElegida(ciudad) {
        var op = ciudad.options[ciudad.selectedIndex];
        return op && op.value ? op.textContent : '';
    }
    function mostrarCiudad(block) {
        var p = partesCiudad(block);
        if (!p.texto || !p.ciudad) return;
        p.texto.value = etiquetaElegida(p.ciudad);
        cerrarOpciones(block);
    }
    function coincidencias(block) {
        var p = partesCiudad(block);
        var q = normaliza(p.texto.value).trim();
        return Array.prototype.filter.call(p.ciudad.options, function (op) {
            return op.value && (!q || normaliza(op.textContent).indexOf(q) !== -1);
        });
    }
    function cerrarOpciones(block) {
        var p = partesCiudad(block);
        if (!p.lista) return;
        p.lista.classList.add('d-none');
        p.lista.innerHTML = '';
        p.texto.setAttribute('aria-expanded', 'false');
        p.texto.removeAttribute('aria-activedescendant');
    }
    function abrirOpciones(block) {
        var p = partesCiudad(block);
        if (!p.lista) return;
        var ops = coincidencias(block);
        if (!p.ciudad.options.length || p.ciudad.options.length === 1) {
            p.lista.innerHTML = '<li class="safra-ciudad-vacio">' +
                (block.querySelector('[name="despacho_country_id"]').value
                    ? 'No hay ciudades para este país.' : 'Elija primero el país.') + '</li>';
        } else if (!ops.length) {
            p.lista.innerHTML = '<li class="safra-ciudad-vacio">Ninguna ciudad coincide.</li>';
        } else {
            p.lista.innerHTML = ops.slice(0, MAX_OPCIONES).map(function (op, n) {
                return '<li role="option" id="safra-ciudad-op-' + n + '" data-value="' + esc(op.value) + '"' +
                    (op.value === p.ciudad.value ? ' aria-selected="true"' : '') + '>' + esc(op.textContent) + '</li>';
            }).join('') + (ops.length > MAX_OPCIONES
                ? '<li class="safra-ciudad-vacio">Siga escribiendo para ver más (' + ops.length + ' coincidencias).</li>' : '');
        }
        p.lista.classList.remove('d-none');
        p.texto.setAttribute('aria-expanded', 'true');
        p.lista._activa = -1;
    }
    function marcarActiva(block, n) {
        var p = partesCiudad(block);
        var items = p.lista.querySelectorAll('li[role="option"]');
        if (!items.length) return;
        n = Math.max(0, Math.min(items.length - 1, n));
        Array.prototype.forEach.call(items, function (li, k) { li.classList.toggle('activa', k === n); });
        items[n].scrollIntoView({ block: 'nearest' });
        p.texto.setAttribute('aria-activedescendant', items[n].id);
        p.lista._activa = n;
    }
    function elegirCiudad(block, valor) {
        var p = partesCiudad(block);
        var antes = p.ciudad.value;
        p.ciudad.value = valor || '';
        mostrarCiudad(block);
        if (p.ciudad.value !== antes) p.ciudad.dispatchEvent(new Event('change', { bubbles: true }));
    }
    function initCiudad(block) {
        var p = partesCiudad(block);
        if (!p.texto || !p.lista || !p.ciudad) return;
        p.texto.addEventListener('focus', function () { p.texto.select(); abrirOpciones(block); });
        p.texto.addEventListener('input', function () { abrirOpciones(block); });
        p.texto.addEventListener('keydown', function (ev) {
            var abierta = !p.lista.classList.contains('d-none');
            if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
                ev.preventDefault();
                if (!abierta) abrirOpciones(block);
                var actual = p.lista._activa;
                marcarActiva(block, ev.key === 'ArrowDown' ? (actual < 0 ? 0 : actual + 1) : Math.max(actual - 1, 0));
            } else if (ev.key === 'Enter' && abierta) {
                ev.preventDefault();
                var items = p.lista.querySelectorAll('li[role="option"]');
                var li = items[p.lista._activa >= 0 ? p.lista._activa : 0];
                if (li) elegirCiudad(block, li.dataset.value);
            } else if (ev.key === 'Escape' && abierta) {
                ev.preventDefault();
                mostrarCiudad(block);
            }
        });
        // mousedown en vez de click: se elige antes de que el campo pierda el foco.
        p.lista.addEventListener('mousedown', function (ev) {
            var li = ev.target.closest('li[role="option"]');
            ev.preventDefault();
            if (li) elegirCiudad(block, li.dataset.value);
        });
        // Al salir sin elegir de la lista: con una sola coincidencia se elige;
        // si no, vuelve la ciudad que estaba (como el campo del cliente).
        p.texto.addEventListener('blur', function () {
            if (p.texto.value !== etiquetaElegida(p.ciudad) && p.texto.value.trim()) {
                var ops = coincidencias(block);
                if (ops.length === 1) { elegirCiudad(block, ops[0].value); return; }
            }
            mostrarCiudad(block);
        });
    }

    function dinero(v) {
        return '$ ' + Math.round(v || 0).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    }

    function subtotalPortal() {
        var total = 0;
        document.querySelectorAll('.pi-final').forEach(function (el) { total += parseFloat(el.dataset.price || 0); });
        return total;
    }

    // Safra (17-dic, 1.4): el embalaje se habilita con «¿Es una Exportación?».
    function syncExportacion(form) {
        var exp = form.querySelector('[name="es_exportacion"]');
        var emb = form.querySelector('.safra-embalaje');
        if (!emb) return;
        var on = !!(exp && exp.checked);
        emb.classList.toggle('d-none', !on);
        var sel = emb.querySelector('[name="embalaje"]');
        if (!on && sel) sel.value = '';
    }

    // Safra (17-dic, 1.5): las categorías aparecen al elegir un confeccionista.
    function syncMaquila(form) {
        var sel = form.querySelector('[name="destino_fabricacion_id"]');
        var cats = form.querySelector('.safra-maquila-categorias');
        if (sel && cats) cats.classList.toggle('d-none', !sel.value);
    }

    function datosFormulario(form) {
        var data = {};
        new FormData(form).forEach(function (value, key) {
            if (value instanceof File) return;
            data[key] = value;
        });
        data.subtotal = subtotalPortal();
        var cliente = document.getElementById('safra-cliente-id');
        if (cliente && cliente.value) data.cliente_id = cliente.value;
        return data;
    }

    // Safra (21-dic): la fecha solicitada debe ser día hábil. El calendario
    // no puede bloquear días sueltos: se avisa debajo y no deja finalizar
    // (al finalizar, la validación E20051 lo revisa de nuevo).
    function revisarFechaCliente(block) {
        var campo = block.querySelector('[name="despacho_fecha_cliente"]');
        var aviso = block.querySelector('.safra-despacho-fecha-aviso');
        if (!campo) return;
        var malo = !!campo.value && (block._noHabiles || []).indexOf(campo.value) !== -1;
        var texto = '';
        if (malo) {
            var p = campo.value.split('-');
            texto = 'El ' + p[2] + '-' + p[1] + '-' + p[0] + ' no es día hábil de despacho: elija otra fecha.';
        }
        campo.setCustomValidity(texto);
        campo.classList.toggle('is-invalid', malo);
        if (aviso) {
            aviso.textContent = texto;
            aviso.classList.toggle('d-none', !malo);
        }
    }

    function pintar(block, r) {
        var q = function (sel) { return block.querySelector(sel); };
        var tipo = q('.safra-despacho-tipo');
        if (tipo) {
            var txt = r.tipo_nombre || '—';
            if (r.tipo === '3' && r.modo_nombre) txt += ' (' + r.modo_nombre + ')';
            tipo.textContent = txt;
        }
        var re = q('.safra-despacho-reexpedicion');
        if (re) {
            re.classList.toggle('d-none', !r.reexpedicion);
            re.textContent = r.reexpedicion_estado === 'autorizada'
                ? 'Reexpedición autorizada por despachos.'
                : 'Reexpedición: queda pendiente de la autorización de despachos.';
        }
        var calc = q('.safra-despacho-fecha-calc');
        if (calc) calc.textContent = r.fecha ? r.fecha.texto : '— (agregue las persianas)';
        var cliente = q('[name="despacho_fecha_cliente"]');
        var maxTxt = q('.safra-despacho-fecha-max');
        if (cliente) {
            if (r.fecha) {
                cliente.min = r.fecha.iso;
                cliente.max = r.maxima ? r.maxima.iso : '';
            }
            if (maxTxt) {
                maxTxt.textContent = r.maxima
                    ? 'Puede pedir hasta el ' + r.maxima.texto + ' (' + r.dias_cliente + ' días hábiles después de la fecha asignada), en día hábil.'
                    : '';
            }
            block._noHabiles = r.no_habiles || [];
            revisarFechaCliente(block);
        }
        var flete = q('.safra-flete');
        if (flete) {
            var f = r.flete || {};
            flete.classList.toggle('d-none', !f.aplica);
            var ft = q('.safra-flete-texto');
            if (ft) {
                ft.textContent = !f.aplica ? '' : f.sujeto
                    ? f.texto + ': sujeto a valoración de despachos (se cobra sin importar el monto del pedido).'
                    : f.texto + ': ' + dinero(f.valor) + ' (IVA incluido). El pedido es inferior a ' +
                      dinero(f.minimo) + ' antes de IVA.';
            }
        }
    }

    function recalcular(block) {
        var form = block.closest('form');
        if (!form) return;
        clearTimeout(block._recalc);
        block._recalc = setTimeout(function () {
            var turno = (block._turnoCalc || 0) + 1;
            block._turnoCalc = turno;
            rpc('/cotizador/ajax/despacho', datosFormulario(form)).then(function (r) {
                if (block._turnoCalc === turno && r) pintar(block, r);
            }).catch(function () { /* sin respuesta: queda lo anterior */ });
        }, 600);
    }

    function init(block) {
        if (block._despachoListo) return;
        block._despachoListo = true;
        var form = block.closest('form');
        var recoge = block.querySelector('[name="recoge_fabrica"]');
        if (recoge) recoge.addEventListener('change', function () { syncRecoge(block); });
        var pais = block.querySelector('[name="despacho_country_id"]');
        if (pais) pais.addEventListener('change', function () { cargarCiudades(block); });
        initCiudad(block);
        if (form) {
            // Cualquier cambio del formulario (persianas, Safra Express, ciudad…) recalcula.
            form.addEventListener('change', function (ev) {
                if (ev.target && ev.target.name === 'es_exportacion') syncExportacion(form);
                if (ev.target && ev.target.name === 'destino_fabricacion_id') syncMaquila(form);
                if (ev.target && ev.target.name === 'despacho_fecha_cliente') { revisarFechaCliente(block); return; }
                recalcular(block);
            });
            syncExportacion(form);
            syncMaquila(form);
        }
        document.addEventListener('safra:total', function () { recalcular(block); });
        syncRecoge(block);
        cargarCiudades(block).then(function () { recalcular(block); });
    }

    // Al editar una cotización: lo que trae guardado (controlador
    // _datos_edicion, clave «despacho»).
    window.safraDespachoCargar = function (datos) {
        var block = document.querySelector('.safra-despacho');
        if (!block || !datos) return;
        init(block);
        var set = function (name, value) {
            var el = block.querySelector('[name="' + name + '"]');
            if (el) el.value = value || '';
        };
        var recoge = block.querySelector('[name="recoge_fabrica"]');
        if (recoge) recoge.checked = !!datos.recoge_fabrica;
        if (datos.country_id) set('despacho_country_id', String(datos.country_id));
        var ciudad = block.querySelector('[name="despacho_city_id"]');
        if (ciudad) ciudad.dataset.selected = datos.city_id ? String(datos.city_id) : '';
        set('despacho_direccion', datos.direccion);
        set('despacho_destinatario', datos.destinatario);
        set('despacho_fecha_cliente', datos.fecha_cliente);
        if (datos.flete_opcion) {
            var radio = block.querySelector('[name="flete_opcion"][value="' + datos.flete_opcion + '"]');
            if (radio) radio.checked = true;
        }
        syncRecoge(block);
        var form = block.closest('form');
        if (form) {
            syncExportacion(form);
            syncMaquila(form);
        }
        cargarCiudades(block).then(function () { recalcular(block); });
    };

    function start() {
        document.querySelectorAll('.safra-despacho').forEach(init);
        // Lo que el cotizador dejó pendiente al editar (arrancó antes).
        if (window.safraDespachoPendiente) {
            var datos = window.safraDespachoPendiente;
            window.safraDespachoPendiente = null;
            window.safraDespachoCargar(datos);
        }
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
}());
