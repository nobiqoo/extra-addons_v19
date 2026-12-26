(function () {
    'use strict';

    var systems = [];
    var currentFabrics = [];
    // Reunión 09-oct (fila 20): familia que exige cada campo de referencia
    // del sistema (Sheer 2 en 1: Referencia 1 Blackout, Referencia 2 Sheer).
    var currentFamilias = {};
    var fabricsById = {};
    var defaultConfig = { fields: [] };
    var defaultSystemId = 0;
    var lineCount = 0;

    var UNIT = { width: 'mts', height: 'mts', width2: 'mts', height2: 'mts', quantity: 'und', extra_chain: 'metros', print_m2: 'm²',
                 segmento_1: 'mts', segmento_2: 'mts', curva_izquierda_m: 'mts', curva_derecha_m: 'mts',
                 segmento_1_u_m: 'mts', segmento_3_m: 'mts' };
    var IMG_BASE = '/website_quotes_safra/static/src/img';
    var IMG_NOTFOUND = IMG_BASE + '/imagenotfound.jpg';

    function esc(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }
    function opt(value, label, selected) {
        return '<option value="' + esc(value) + '"' + (selected ? ' selected' : '') + '>' + esc(label) + '</option>';
    }
    function money(n) { return '$ ' + Math.round(n || 0).toLocaleString('es-CO'); }

    function rpc(url, params) {
        return fetch(url, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params }),
        }).then(function (r) { return r.json(); }).then(function (d) { return d.result; });
    }

    function buildSystemOptions(selectedId) {
        var html = opt('', '-- Seleccione --', false);
        systems.forEach(function (s) { html += opt(s.id, s.name, String(s.id) === String(selectedId)); });
        return html;
    }
    function fabricOptions(code) {
        // Sprint1-rev: las telas sin stock se muestran en gris (deshabilitadas)
        // en lugar de ocultarse, para que el cliente sepa que existen.
        var html = opt('', '-- Seleccione --', false);
        var familia = currentFamilias[code];
        currentFabrics.forEach(function (f) {
            if (familia && !f[familia]) return;
            if (f.available === false) {
                html += '<option value="' + esc(f.id) + '" disabled>' + esc(f.name) + ' (sin stock)</option>';
            } else {
                html += opt(f.id, f.name, false);
            }
        });
        return html;
    }

    // --- Render de un control según tipo (estilo cliente) ---
    function renderControl(f, idx) {
        var name = f.code + '_' + idx;
        var req = f.required ? ' required' : '';
        var ph = f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : '';
        var unit = UNIT[f.code];
        // Fase 5.4a: Tela Cabezal Forrado y Tela de Cenefa se llenan con las
        // telas ya elegidas. Reunión 28-oct (fila 89): lo dice el Catálogo de
        // campos («Opciones: telas elegidas»), con o sin el color.
        if (f.telas_elegidas) {
            return '<select name="' + name + '" class="form-select fld-input sel-telas-pedido"' +
                ' data-telas-de="' + esc(f.telas_elegidas) + '"' + req + '>' +
                '<option value="">-- Seleccione la tela --</option></select>';
        }
        switch (f.type) {
            case 'fabric':
                var target = f.code.replace('fabric_id', 'color_id');
                return '<select name="' + name + '" class="form-select sel-fabric" data-color-target="' + target + '"' + req + '>' + fabricOptions(f.code) + '</select>';
            case 'color':
                return '<select name="' + name + '" class="form-select sel-color"' + req + ' disabled><option value="">-- Seleccione referencia --</option></select>';
            case 'boolean':
                return renderToggle(name, f.default === '1' || f.default === true);
            case 'design':
                // Puntos 10-11: el diseño se elige directo en la galería con
                // imágenes (sin select); el input oculto guarda el código.
                // OBS 11-sep: el check «Diseño propio» solo aplica al diseño
                // de impresión (custom_design); la textura es solo catálogo.
                designOptionsByIdx[idx + ':' + f.code] = f.options || [];
                return '<input type="hidden" name="' + name + '" class="fld-input">' +
                    '<button type="button" class="btn-design-gallery"><i class="fa fa-th"></i> Ver catálogo con imágenes</button>' +
                    (f.code === 'custom_design'
                        ? '<label class="design-own-check"><input type="checkbox" class="chk-design-own"> Diseño propio (subir mi imagen sin buscar en el catálogo)</label>' +
                          // Reunión 02-dic: imagen del banco 123RF por su código.
                          '<label class="design-own-check"><input type="checkbox" class="chk-design-123rf"> Imagen de 123RF (digitar el código de la imagen)</label>'
                        : '') +
                    '<div class="design-preview d-none"><img alt="Diseño elegido"/><span class="dp-name"></span>' +
                    '  <a href="#" class="dp-clear" title="Quitar el diseño elegido">Quitar</a></div>' +
                    '<div class="design-gallery d-none"></div>';
            case 'ref_categoria': // P16/5.1: tabla de productos de la categoría
            case 'selection':
                // 24-nov (hallazgo R-044): el «Valor por defecto» puede ser el
                // código de la opción o su nombre / etiqueta («Cabezal
                // Cuadrado»): se elige la primera opción que coincida.
                var defectoTomado = false;
                var esValorDefecto = function (it, def) {
                    if (defectoTomado || def === undefined || def === null || def === '') return false;
                    var norm = function (t) { return String(t || '').trim().toLowerCase(); };
                    var hit = it.value === def || norm(it.value) === norm(def) ||
                        norm(it.label) === norm(def) || (it.eti && norm(it.eti) === norm(def)) ||
                        // Hallazgo R-044: «sin» (valor de antes) es la opción «Sin …»
                        // de Referencias (la línea sin producto).
                        (norm(def) === 'sin' && !!it.sin);
                    if (hit) defectoTomado = true;
                    return hit;
                };
                var o = '<option value="">-- Seleccione uno --</option>';
                (f.options || []).forEach(function (it) {
                    // Fase 5.1: dmax = densidad máxima de tela que soporta el
                    // insumo; 5.4a: forrado/cargador gobiernan campos
                    // dependientes del cabezal y el motor.
                    o += '<option value="' + esc(it.value) + '"' +
                        (it.img ? ' data-img="' + esc(it.img) + '"' : '') +
                        (it.seg ? ' data-seg="' + esc(it.seg) + '"' : '') +
                        (it.dmax ? ' data-dmax="' + esc(it.dmax) + '"' : '') +
                        (it.forrado !== undefined ? ' data-forrado="' + esc(it.forrado) + '"' : '') +
                        (it.cargador !== undefined ? ' data-cargador="' + esc(it.cargador) + '"' : '') +
                        (it.ref ? ' data-ref="' + esc(it.ref) + '"' : '') +
                        (it.eti ? ' data-eti="' + esc(it.eti) + '"' : '') +
                        (it.sin ? ' data-sin="1"' : '') +
                        // Sprint 1.5: opción que depende de otro campo y,
                        // en los rieles desde Referencias, vías y Velcrado.
                        (it.dep ? ' data-dep-field="' + esc(it.dep) + '" data-dep-value="' + esc(it.depv || '') + '"' : '') +
                        // Tarea 13104 (punto 4): segunda condición (se cumplen las dos).
                        (it.dep2 ? ' data-dep2-field="' + esc(it.dep2) + '" data-dep2-value="' + esc(it.depv2 || '') + '"' : '') +
                        // Hallazgo R-034: condiciones de la línea de Referencias
                        // («Se activa con»: varios campos, se cumplen todos).
                        (it.conds && it.conds.length ? ' data-conds="' + esc(JSON.stringify(it.conds)) + '"' : '') +
                        (it.canales ? ' data-canales="' + esc(it.canales) + '"' : '') +
                        (it.velcrado ? ' data-velcrado="1"' : '') +
                        (it.fml ? ' data-fml="1"' : '') +
                        (it.cons ? ' data-cons="1"' : '') +
                        // Reunión 15-oct: solo con ciertas telas (fila 50) o
                        // solo con ciertos tubos (fila 68). Reunión 28-oct:
                        // telas con las que la línea no sirve.
                        (it.telas && it.telas.length ? ' data-telas="' + esc(it.telas.join(',')) + '"' : '') +
                        (it.sin_telas && it.sin_telas.length ? ' data-sin-telas="' + esc(it.sin_telas.join(',')) + '"' : '') +
                        (it.tubos && it.tubos.length ? ' data-tubos="' + esc(it.tubos.join('|')) + '"' : '') +
                        // Acta del 30-oct (Tubo, punto 8): sin existencias, en
                        // gris como las telas.
                        (it.available === 0 ? ' data-sin-stock="1" disabled' : '') +
                        (esValorDefecto(it, f.default) && it.available !== 0 ? ' selected' : '') + '>' +
                        esc(it.label) + (it.available === 0 ? SIN_STOCK : '') + '</option>';
                });
                // Revisión 17-sep: opciones con imagen (aperturas, planos,
                // perfiles) — miniaturas elegibles bajo el desplegable.
                // Pendientes 24-sep (8.2/8.3): modo de presentación por
                // campo — lista / lista+miniaturas / lista+foto grande /
                // solo botones; en automático, solo botones cuando TODAS
                // las opciones tienen imagen.
                var withImg = (f.options || []).filter(function (it) { return it.img; });
                var mode = f.display || 'auto';
                if (mode === 'auto') {
                    mode = !withImg.length ? 'list'
                        : (withImg.length === (f.options || []).length ? 'buttons' : 'list_thumbs');
                }
                if (!withImg.length) mode = 'list';
                // Revisión 30-oct: con dobladillos (opciones con consumo) la
                // lista muestra el alto máximo de cada uno y si aplica.
                if ((f.options || []).some(function (it) { return it.cons; })) mode = 'tabla';
                var hideSel = mode === 'buttons' || mode === 'list_thumbs' || mode === 'tabla';
                var selHtml = '<select name="' + name + '" class="form-select fld-input' +
                    (hideSel ? ' sel-img-only' : '') + '"' +
                    ' data-display="' + mode + '"' +
                    // Tarea 13104: listas que se rearman en el portal (Canal
                    // del Control) vuelven a tomar el valor por defecto.
                    (f.default ? ' data-default="' + esc(f.default) + '"' : '') + req + '>' + o + '</select>';
                if (mode === 'buttons') {
                    selHtml += '<div class="opt-thumbs" data-for="' + name + '">' +
                        (f.options || []).filter(function (it) { return it.value; }).map(function (it) {
                            var sinStock = it.available === 0 ? SIN_STOCK : '';
                            return '<div class="opt-thumb' + (it.img ? '' : ' opt-thumb-text') +
                                (sinStock ? ' opt-thumb-disabled' : '') + '" data-value="' + esc(it.value) +
                                '" title="' + esc(it.label + sinStock) + '">' +
                                (it.img ? '<img loading="lazy" src="' + esc(it.img) + '" alt=""/>' : '') +
                                '<span>' + esc(it.label + sinStock) + '</span></div>';
                        }).join('') + '</div>';
                }
                // 29-sep (8.3): «Lista con foto pequeña» = desplegable
                // propio con la miniatura JUNTO a cada opción (el select
                // nativo no pinta imágenes); el select oculto conserva el
                // valor y la validación, y el menú se regenera desde sus
                // opciones al abrir (respeta kits/densidad/filtros).
                if (mode === 'list_thumbs' || mode === 'tabla') {
                    selHtml += '<div class="sel-imgdrop' + (mode === 'tabla' ? ' sid-tabla' : '') + '" data-for="' + name + '">' +
                        '<button type="button" class="sid-toggle">' +
                        '<span class="sid-thumb"></span>' +
                        '<span class="sid-label">-- Seleccione uno --</span>' +
                        '<span class="sid-caret">▾</span></button>' +
                        '<div class="sid-menu d-none"></div></div>';
                }
                return selHtml;
            case 'integer':
            case 'float':
                // 24-nov (hallazgo R-016): en los sistemas sin tela con máximo
                // de lamas (rieles armados), «Lamas/Telos Tela 1» es una lista
                // de 1 al máximo calculado; arranca en el máximo y se puede
                // escoger uno menor.
                if (f.code === 'lamas_tela_1' && f.lamas_lista) {
                    // Mientras no hay máximo, de 1 a 60: así una cotización que
                    // se edita conserva lo elegido hasta que se calcule.
                    var opsLamas = '<option value="">Se calcula al digitar ancho y elegir apertura</option>';
                    for (var nl = 1; nl <= 60; nl++) opsLamas += '<option value="' + nl + '">' + nl + '</option>';
                    return '<select name="' + name + '" class="form-select fld-input" data-lamas-lista="1"' + req + '>' +
                        opsLamas + '</select>';
                }
                var step = f.type === 'integer' ? '1' : '0.001';
                var dimClass = (f.code === 'width' || f.code === 'height') ? ' inp-dim' : '';
                // «Solo lectura» del Catálogo de campos (p. ej. M² de
                // impresión, calculado); el máximo de lamas calculado sigue
                // siendo de solo lectura por su condición.
                var ro = (f.readonly || (f.code === 'quantity_lamas' && f.max_lamas)) ? ' readonly' : '';
                // Pendientes 24-sep (9.1): el máximo de lamas se calcula
                // con ancho + apertura — mientras falten, el campo lo dice
                // en vez de quedar vacío sin explicación.
                if (f.code === 'quantity_lamas' && f.max_lamas && !ph) {
                    ph = ' placeholder="Se calcula al digitar ancho y elegir apertura"';
                }
                // Pendientes 24-sep (5.1): los enteros (Cantidad, lamas…)
                // no aceptan decimales ni desde el teclado.
                var intAttr = f.type === 'integer' ? ' inputmode="numeric" data-int="1"' : '';
                var inp = '<input type="number" step="' + step + '" min="0" name="' + name + '" class="form-control fld-input' + dimClass + '" value="' + esc(f.default || '') + '"' + req + ph + ro + intAttr + '>';
                // Mejoras Sprint 1.1 (21-oct, fila 18): el máximo calculado
                // va con el texto de Safra al lado.
                if (f.code === 'quantity_lamas' && f.max_lamas && f.max_lamas_texto) {
                    return '<div class="max-lamas-box">' + inp + '<p class="max-lamas-txt">' +
                        esc(f.max_lamas_texto) + '</p></div>';
                }
                if (unit) {
                    return '<div class="input-group">' + inp + '<span class="input-group-text">' + esc(unit) + '</span></div>';
                }
                return inp;
            default: // char
                // Localización y Nombre secuencia: lista desplegable que
                // también acepta texto libre (F14 / F6 de la matriz).
                var listAttr = '';
                if (f.code === 'location') listAttr = ' list="safra-espacios"';
                if (f.code === 'sequence_name') listAttr = ' list="safra-secuencias"';
                // «Solo lectura» del Catálogo de campos (p. ej. el Ancho del
                // Telo, que lo fija la combinación elegida en la tabla).
                var roChar = f.readonly ? ' readonly' : '';
                // 29-sep (16.2): los campos de comentarios se escriben en
                // área de texto, no en una línea.
                if ((f.code || '').indexOf('comentario') !== -1 || f.code === 'description') {
                    return '<textarea name="' + name + '" class="form-control fld-input" rows="2"' + req + ph + roChar + '></textarea>';
                }
                return '<input type="text" name="' + name + '" class="form-control fld-input" value="' + esc(f.default || '') + '"' + req + ph + listAttr + roChar + '>';
        }
    }

    function renderToggle(name, on) {
        return '<span class="safra-toggle' + (on ? ' on' : '') + '" data-toggle-for="' + name + '" role="switch" tabindex="0">' +
            '<span class="safra-toggle-knob"></span>' +
            '<span class="safra-toggle-text">' + (on ? 'Sí' : 'No') + '</span>' +
            '<input type="checkbox" name="' + name + '" value="1" class="fld-input" hidden' + (on ? ' checked' : '') + '>' +
            '</span>';
    }

    // --- Una fila etiqueta | control | precio ---
    function renderField(f, idx) {
        var dataset =
            ' data-field="' + esc(f.code) + '"' +
            (f._flowlock ? ' data-flowlock="1"' : '') +
            (f.depends ? ' data-depends-field="' + esc(f.depends.field) + '" data-depends-value="' + esc(f.depends.value == null ? '' : f.depends.value) + '"' : '') +
            (f.flag ? ' data-flag="' + esc(f.flag) + '"' : '') +
            (f.fml ? ' data-fml="1"' : '');
        var help = f.help ? '<span class="safra-help">' + esc(f.help) + '</span>' : '';
        // Ajustes 20 y 22-oct: avisos de las opciones con fórmula (riel o
        // cenefa dividida, corte por paños…).
        if (f.fml) help += '<div class="fml-aviso d-none"></div>';
        var note = f.note ? '<div class="safra-note">' + esc(f.note) + '</div>' : '';
        // «Solo lectura» del Catálogo de campos: marca propia del campo, aparte
        // de los bloqueos por condición (p. ej. Alineado con Mismo cabezal),
        // que no la quitan.
        var cls = 'safra-row safra-field' + (f.required ? ' req' : '') + (f.highlight ? ' highlight' : '') +
            (f.readonly ? ' fld-solo-lectura' : '');
        return '<div class="' + cls + '"' + dataset + '>' +
            '  <div class="safra-label">' + esc(f.label) + '</div>' +
            '  <div class="safra-control">' + renderControl(f, idx) + help + note + '</div>' +
            '  <div class="safra-price" data-price-for="' + esc(f.code) + '"></div>' +
            '</div>';
    }

    // Opciones del catálogo de diseños por tarjeta (para preview y galería).
    var designOptionsByIdx = {};

    // Selector visual del diseño (sin select): check "Diseño propio" (OTROS
    // directo), galería de imágenes del catálogo (como el portal del
    // cliente) y vista previa del diseño elegido con opción de quitarlo.
    // Códigos de los campos tipo diseño presentes en la tarjeta.
    function designFieldCodes(card) {
        var codes = [];
        card.querySelectorAll('.safra-field .design-gallery').forEach(function (g) {
            var row = g.closest('.safra-field');
            if (row) codes.push(row.getAttribute('data-field'));
        });
        return codes;
    }

    function updateDesignPreview(card, idx, code) {
        var row = card.querySelector('.safra-field[data-field="' + code + '"]');
        var input = card.querySelector('[name="' + code + '_' + idx + '"]');
        var prev = row && row.querySelector('.design-preview');
        if (!input || !prev) return;
        var opts = designOptionsByIdx[idx + ':' + code] || [];
        var opt = opts.filter(function (o) { return o.value === input.value; })[0];
        var img = prev.querySelector('img');
        if (opt && opt.img) {
            img.src = opt.img;
            img.onerror = function () { img.removeAttribute('src'); };
            prev.querySelector('.dp-name').textContent = opt.label;
            prev.classList.remove('d-none');
        } else {
            prev.classList.add('d-none');
        }
    }

    // Refleja el valor actual en los pickers (al duplicar una persiana).
    function syncDesignPicker(card, idx) {
        designFieldCodes(card).forEach(function (code) {
            var row = card.querySelector('.safra-field[data-field="' + code + '"]');
            var input = card.querySelector('[name="' + code + '_' + idx + '"]');
            if (!row || !input) return;
            var chk = row.querySelector('.chk-design-own');
            var chk123 = row.querySelector('.chk-design-123rf');
            var btn = row.querySelector('.btn-design-gallery');
            var own = input.value === 'OTROS';
            var rf = input.value === '123RF';
            if (chk) chk.checked = own;
            if (chk123) chk123.checked = rf;
            if (btn && chk) btn.classList.toggle('d-none', own || rf);
            updateDesignPreview(card, idx, code);
        });
    }

    function bindDesignPicker(card, idx) {
        designFieldCodes(card).forEach(function (code) {
            bindOneDesignPicker(card, idx, code);
        });
    }

    function bindOneDesignPicker(card, idx, code) {
        var row = card.querySelector('.safra-field[data-field="' + code + '"]');
        if (!row) return;
        var input = card.querySelector('[name="' + code + '_' + idx + '"]');
        var chk = row.querySelector('.chk-design-own');
        var btn = row.querySelector('.btn-design-gallery');
        var gallery = row.querySelector('.design-gallery');
        var prev = row.querySelector('.design-preview');
        if (!input) return;

        var setValue = function (value) {
            input.value = value;
            updateDesignPreview(card, idx, code);
            evalConditionals(card);
            updateSummary(card);
        };

        var chk123 = row.querySelector('.chk-design-123rf');
        // «Diseño propio» e «Imagen de 123RF» se excluyen: con cualquiera de
        // los dos no se elige del catálogo.
        [[chk, 'OTROS', chk123], [chk123, '123RF', chk]].forEach(function (par) {
            var caja = par[0], valor = par[1], otra = par[2];
            if (!caja) return;
            caja.addEventListener('change', function () {
                if (caja.checked && otra) otra.checked = false;
                btn.classList.toggle('d-none', caja.checked);
                gallery.classList.add('d-none');
                setValue(caja.checked ? valor : '');
            });
        });

        prev.querySelector('.dp-clear').addEventListener('click', function (e) {
            e.preventDefault();
            setValue('');
        });

        btn.addEventListener('click', function () {
            if (!gallery.classList.contains('d-none')) { gallery.classList.add('d-none'); return; }
            if (!gallery.innerHTML) {
                // Galería perezosa: solo se construye la primera vez; las
                // imágenes cargan lazy y las rotas se ocultan solas.
                var html = '';
                (designOptionsByIdx[idx + ':' + code] || []).forEach(function (o) {
                    if (!o.value || !o.img) return;
                    html += '<div class="dg-item" data-value="' + esc(o.value) + '" title="' + esc(o.label) + '">' +
                        '<img loading="lazy" src="' + esc(o.img) + '" alt="" onerror="this.closest(\'.dg-item\').remove()"/>' +
                        '<span>' + esc(o.label) + '</span></div>';
                });
                // R-072: buscador por nombre del diseño (código o descripción).
                gallery.innerHTML = html
                    ? '<input type="search" class="form-control form-control-sm dg-buscar" ' +
                      'placeholder="Buscar diseño por nombre" autocomplete="off"/>' + html +
                      '<div class="dg-vacio text-muted small d-none">Ningún diseño coincide con la búsqueda.</div>'
                    : '<div class="text-muted small">El catálogo no tiene imágenes.</div>';
                var buscar = gallery.querySelector('.dg-buscar');
                if (buscar) buscar.addEventListener('input', function () {
                    var q = buscar.value.trim().toLowerCase();
                    var hay = 0;
                    gallery.querySelectorAll('.dg-item').forEach(function (it) {
                        var ok = !q || (it.getAttribute('title') || '').toLowerCase().indexOf(q) !== -1 ||
                            (it.getAttribute('data-value') || '').toLowerCase().indexOf(q) !== -1;
                        it.classList.toggle('d-none', !ok);
                        if (ok) hay++;
                    });
                    gallery.querySelector('.dg-vacio').classList.toggle('d-none', !!hay);
                });
                gallery.addEventListener('click', function (e) {
                    var item = e.target.closest('.dg-item');
                    if (!item) return;
                    gallery.classList.add('d-none');
                    setValue(item.getAttribute('data-value'));
                });
            }
            gallery.classList.remove('d-none');
        });
    }

    // Diseño personalizado (puntos 10-11): archivo + comentario + análisis
    // de dimensiones en vivo. Visible solo con "Diseño Impresión" activo y
    // tela estampable (mismos mecanismos depends/flag del resto de campos).
    // La persiana que viene de una guardada manda de
    // cuál es («diseno_de_N») y muestra el archivo de diseño que ya tiene: se
    // conserva si no se adjunta otro.
    function marcarDisenoGuardado(card) {
        var idx = card.getAttribute('data-idx');
        if (!card._disenoDe) return;
        var hid = card.querySelector('input[name="diseno_de_' + idx + '"]');
        if (!hid) {
            hid = document.createElement('input');
            hid.type = 'hidden';
            hid.name = 'diseno_de_' + idx;
            card.appendChild(hid);
        }
        hid.value = card._disenoDe;
        var block = card.querySelector('.safra-design-block');
        if (!block || !card._disenoNombre) return;
        var nota = block.querySelector('.design-file-actual');
        if (!nota) {
            nota = document.createElement('div');
            nota.className = 'design-file-actual small text-success mt-1';
            var fi = block.querySelector('.safra-design-file');
            fi.parentNode.insertBefore(nota, fi.nextSibling);
        }
        nota.textContent = 'Archivo guardado: ' + card._disenoNombre + ' (se conserva si no adjunta otro).';
    }

    function designUploadBlock(idx, flag) {
        // Ajuste de pruebas (10-sep): el archivo solo aplica al «Diseño
        // propio» (OTROS) — los diseños del catálogo ya tienen su imagen.
        // Safra (14-dic): la marca de tela es la del campo «Diseño
        // Personalizado»; en un sistema sin tela no llega y no se exige.
        var fl = flag ? ' data-flag="' + esc(flag) + '"' : '';
        return '<div class="safra-row safra-field safra-design-block" data-field="design_upload"' +
            ' data-depends-field="custom_design" data-depends-value="OTROS"' + fl + '>' +
            '  <div class="safra-label">Archivo del diseño</div>' +
            '  <div class="safra-control">' +
            '    <input type="file" name="design_file_' + idx + '" class="form-control safra-design-file" accept=".jpg,.jpeg,.png,.pdf">' +
            '    <span class="safra-help">Adjunte la imagen o PDF del diseño a imprimir (formato de aprobación)</span>' +
            '    <div class="safra-design-analysis"></div>' +
            '  </div>' +
            '  <div class="safra-price"></div>' +
            '</div>' +
            // Reunión 02-dic: la imagen de 123RF va por su código (el ID que
            // muestra la página con la marca de agua); el área de diseño la
            // busca con él desde el ticket.
            '<div class="safra-row safra-field" data-field="design_code_123rf"' +
            ' data-depends-field="custom_design" data-depends-value="123RF"' + fl + '>' +
            '  <div class="safra-label">Código de la imagen en 123RF <span class="text-danger">*</span></div>' +
            '  <div class="safra-control">' +
            '    <input type="text" name="design_code_123rf_' + idx + '" class="form-control" maxlength="40"' +
            '      autocomplete="off" placeholder="Ej.: 123456789">' +
            '    <span class="safra-help">Digite el código (ID) que aparece en la página de la imagen en 123rf.com</span>' +
            '  </div>' +
            '  <div class="safra-price"></div>' +
            '</div>' +
            '<div class="safra-row safra-field" data-field="design_comment"' +
            ' data-depends-field="custom_design" data-depends-value="OTROS,123RF"' + fl + '>' +
            '  <div class="safra-label">Comentario para diseño</div>' +
            '  <div class="safra-control">' +
            '    <textarea name="design_comment_' + idx + '" class="form-control" rows="2" placeholder="Comentario para el área de diseño (opcional)"></textarea>' +
            '  </div>' +
            '  <div class="safra-price"></div>' +
            '</div>';
    }

    // Análisis de dimensiones en vivo: resolución de la imagen vs medidas
    // reales de la persiana (DPI efectivo) y proporción. El backend repite
    // el análisis con la imagen ya guardada (versión autoritativa).
    var DESIGN_DPI_MIN = 40, DESIGN_DPI_GOOD = 80;
    function updateDesignAnalysis(card, idx) {
        var input = card.querySelector('[name="design_file_' + idx + '"]');
        var out = card.querySelector('.safra-design-analysis');
        if (!input || !out) return;
        var file = input.files && input.files[0];
        if (!file) { out.innerHTML = ''; return; }
        if (!/^image\//.test(file.type)) {
            out.innerHTML = '<div class="alert alert-info py-1 px-2 mt-1 mb-0">PDF adjunto: la resolución la validará el área de diseño.</div>';
            return;
        }
        var w = parseFloat((card.querySelector('[name="width_' + idx + '"]') || {}).value) || 0;
        var h = parseFloat((card.querySelector('[name="height_' + idx + '"]') || {}).value) || 0;
        var url = URL.createObjectURL(file);
        var img = new Image();
        img.onload = function () {
            URL.revokeObjectURL(url);
            // Criterios del sistema (Diseño de impresión: aceptación de la imagen).
            var crit = (card._safraConfig || {}).diseno || {};
            var dpiMin = crit.dpi_min || DESIGN_DPI_MIN, dpiGood = crit.dpi_opt || DESIGN_DPI_GOOD;
            var maxRatio = (crit.proporcion || 10) / 100;
            var msgs = ['Imagen de ' + img.naturalWidth + ' × ' + img.naturalHeight + ' px.'];
            var cls = 'alert-success';
            if (w && h) {
                var dpi = Math.min(img.naturalWidth / (w * 39.3701), img.naturalHeight / (h * 39.3701));
                msgs.push('Resolución efectiva para ' + w.toFixed(2) + ' × ' + h.toFixed(2) + ' m: ' + Math.round(dpi) + ' DPI.');
                if (dpi < dpiMin) {
                    cls = 'alert-danger';
                    msgs.push('Resolución baja para el tamaño de la persiana (mínimo recomendado ' + dpiMin + ' DPI): la impresión puede verse pixelada.');
                } else if (dpi < dpiGood) {
                    cls = 'alert-warning';
                    msgs.push('Resolución aceptable (recomendado ' + dpiGood + ' DPI o más).');
                } else {
                    msgs.push('Resolución óptima para impresión.');
                }
                var ratioImg = img.naturalHeight ? img.naturalWidth / img.naturalHeight : 0;
                var ratioBlind = w / h;
                if (ratioBlind && Math.abs(ratioImg - ratioBlind) / ratioBlind > maxRatio) {
                    if (cls === 'alert-success') cls = 'alert-warning';
                    msgs.push('La proporción de la imagen (' + ratioImg.toFixed(2) + ') no coincide con la de la persiana (' + ratioBlind.toFixed(2) + '): el diseño se recortará o deformará.');
                }
            } else {
                msgs.push('Digite ancho y alto para calcular la resolución efectiva.');
            }
            // Ajustes 20-oct (fila 80): el diseño propio ya no se restringe:
            // el área de diseño lo revisa y lo ajusta; los datos son una guía.
            msgs.unshift('El área de diseño revisará el archivo y lo ajustará a la medida de la persiana.');
            out.innerHTML = '<div class="alert alert-info py-1 px-2 mt-1 mb-0">' + msgs.map(esc).join('<br>') + '</div>';
        };
        img.onerror = function () {
            URL.revokeObjectURL(url);
            out.innerHTML = '<div class="alert alert-warning py-1 px-2 mt-1 mb-0">No fue posible leer la imagen; el área de diseño la validará.</div>';
        };
        img.src = url;
    }

    // Punto 15 (OBS REU TELAS) + reunión 11-sep: en los sistemas con varias
    // telas (Panel, Vertical, Vintage) las telas 2..5 NO repintan controles
    // en el formulario: se agregan en un MODAL (como el «Agregar producto
    // Combinado» del portal del cliente) y queda un resumen informativo con
    // Editar/Eliminar. Los pares ocultos siguen siendo el almacenamiento que
    // viaja en el submit. Los pares requeridos (2 en 1) quedan fijos inline.
    function setupDynamicTelas(card) {
        var idx = card.getAttribute('data-idx');
        var slots = [];
        for (var n = 2; n <= 5; n++) {
            var wrapF = card.querySelector('.safra-field[data-field="fabric_id_' + n + '"]');
            var wrapC = card.querySelector('.safra-field[data-field="color_id_' + n + '"]');
            if (!wrapF || !wrapC || wrapF.classList.contains('req')) continue;
            slots.push({
                n: n, wrapF: wrapF, wrapC: wrapC,
                wrapCoord: card.querySelector('.safra-field[data-field="coordinado_tela_' + n + '"]'),
                wrapLamas: card.querySelector('.safra-field[data-field="lamas_tela_' + n + '"]'),
                wrapSesgo: card.querySelector('.safra-field[data-field="sesgo_tela_' + n + '"]'),
            });
        }
        var oldBox = card.querySelector('.safra-telas-box');
        if (oldBox) oldBox.remove();
        if (!slots.length) return;

        function inp(code) { return card.querySelector('[name="' + code + '_' + idx + '"]'); }
        function slotInp(s, base) { return inp(base + '_' + s.n); }
        function optText(sel) {
            return (sel && sel.value && sel.options[sel.selectedIndex]) ? sel.options[sel.selectedIndex].text : '';
        }

        // Los pares 2..5 son solo almacenamiento: nunca se pintan inline.
        slots.forEach(function (s) {
            [s.wrapF, s.wrapC, s.wrapCoord, s.wrapLamas, s.wrapSesgo].forEach(function (w) {
                if (w) w.classList.add('tela-hidden');
            });
        });

        // Caja de resumen + botón, en el lugar del primer par oculto.
        var box = document.createElement('div');
        box.className = 'safra-row safra-telas-box';
        box.innerHTML = '<div class="safra-label">Telas adicionales</div>' +
            '<div class="safra-control">' +
            '  <div class="telas-resumen"></div>' +
            '  <button type="button" class="btn-add-tela"><i class="fa fa-plus"></i> Agregar tela</button>' +
            '</div><div></div>';
        slots[0].wrapF.parentNode.insertBefore(box, slots[0].wrapF);
        var resumen = box.querySelector('.telas-resumen');
        var btnAdd = box.querySelector('.btn-add-tela');

        function filledSlots() {
            return slots.filter(function (s) { var f = slotInp(s, 'fabric_id'); return f && f.value; });
        }
        function renderResumen() {
            var rows = '';
            filledSlots().forEach(function (s) {
                var fSel = slotInp(s, 'fabric_id');
                var cSel = slotInp(s, 'color_id');
                var coordSel = slotInp(s, 'coordinado_tela');
                var lamasEl = slotInp(s, 'lamas_tela');
                var sesgoSel = slotInp(s, 'sesgo_tela');
                var parts = [optText(fSel), optText(cSel)];
                if (coordSel && coordSel.value) parts.push('Coordinado ' + optText(coordSel));
                if (sesgoSel && sesgoSel.value) parts.push('Sesgo ' + optText(sesgoSel));
                if (lamasEl && lamasEl.value) parts.push(lamasEl.value + ' lamas');
                rows += '<div class="tela-res-item" data-n="' + s.n + '">' +
                    '<span class="tri-text">' + esc(parts.filter(Boolean).join(' · ')) + '</span>' +
                    '<span class="tri-actions">' +
                    '<button type="button" class="btn-line tri-edit" title="Editar esta tela"><i class="fa fa-pencil"></i></button>' +
                    '<button type="button" class="btn-line tri-del" title="Eliminar esta tela"><i class="fa fa-trash"></i></button>' +
                    '</span></div>';
            });
            resumen.innerHTML = rows;
            btnAdd.style.display = filledSlots().length < slots.length ? '' : 'none';
        }

        function afterChange() {
            renderResumen();
            evalConditionals(card);
            fetchPrice(card);
            updateSummary(card);
        }

        // ---- Modal (uno global, se reconstruye por uso) ----
        function openTelaModal(editN) {
            var slot = editN
                ? slots.filter(function (s) { return s.n === editN; })[0]
                : slots.filter(function (s) { var f = slotInp(s, 'fabric_id'); return f && !f.value; })[0];
            if (!slot) return;
            var fSel = slotInp(slot, 'fabric_id');
            var coordSel = slotInp(slot, 'coordinado_tela');
            var lamasEl = slotInp(slot, 'lamas_tela');
            var sesgoSel = slotInp(slot, 'sesgo_tela');

            var old = document.getElementById('safra-tela-overlay');
            if (old) old.remove();
            // Revisión 17-sep: la misma referencia se puede repetir con otro
            // color, así que el modal ofrece todas las referencias.
            var refOpts = '<option value="">-- Seleccione --</option>';
            Array.prototype.forEach.call(fSel.options, function (o) {
                if (!o.value) return;
                refOpts += '<option value="' + esc(o.value) + '"' + (o.disabled ? ' disabled' : '') +
                    (o.value === fSel.value ? ' selected' : '') + '>' + esc(o.text) + '</option>';
            });
            var coordHtml = '';
            if (coordSel) {
                var co = '';
                Array.prototype.forEach.call(coordSel.options, function (o) {
                    co += '<option value="' + esc(o.value) + '"' + (o.value === coordSel.value ? ' selected' : '') + '>' + esc(o.text) + '</option>';
                });
                coordHtml = '<label>Coordinado<select id="tm-coord" class="form-select">' + co + '</select></label>';
            }
            // Revisión 17-sep: sesgo por tela — solo si la tela elegida en
            // el modal es sesgable (flag de la referencia).
            var sesgoHtml = '';
            if (sesgoSel) {
                var so = '';
                Array.prototype.forEach.call(sesgoSel.options, function (o) {
                    so += '<option value="' + esc(o.value) + '"' + (o.value === sesgoSel.value ? ' selected' : '') + '>' + esc(o.text) + '</option>';
                });
                sesgoHtml = '<label id="tm-sesgo-row" class="d-none">Sesgo<select id="tm-sesgo" class="form-select">' + so + '</select></label>';
            }
            var lamasHtml = lamasEl
                ? '<label>Cantidad de Lamas<input type="number" id="tm-lamas" class="form-control" min="0" step="1" value="' + esc(lamasEl.value || '') + '">' +
                  '<span class="safra-help">Aplica solo para la tela seleccionada</span></label>'
                : '';

            var ov = document.createElement('div');
            ov.id = 'safra-tela-overlay';
            ov.innerHTML = '<div class="safra-tela-modal">' +
                '<h3>' + (editN ? 'Editar tela' : 'Agregar tela') + '</h3>' +
                '<label>Referencia<select id="tm-ref" class="form-select">' + refOpts + '</select></label>' +
                '<label>Color<select id="tm-color" class="form-select" disabled><option value="">-- Seleccione referencia --</option></select></label>' +
                coordHtml + sesgoHtml + lamasHtml +
                '<div class="tm-error"></div>' +
                '<div class="tm-footer">' +
                '  <button type="button" class="btn-safra-light tm-cancel">Cancelar</button>' +
                '  <button type="button" class="btn-safra tm-ok"><i class="fa fa-check"></i> Combinar</button>' +
                '</div></div>';
            // Dentro del contenedor del cotizador para heredar los estilos
            // de botones (scoped a .safra-quoter); el overlay es fixed.
            (document.querySelector('.safra-quoter') || document.body).appendChild(ov);
            var tmRef = ov.querySelector('#tm-ref');
            var tmColor = ov.querySelector('#tm-color');

            function loadModalColors(selected) {
                if (!tmRef.value) {
                    tmColor.innerHTML = '<option value="">-- Seleccione referencia --</option>';
                    tmColor.disabled = true; return;
                }
                tmColor.innerHTML = '<option value="">Cargando...</option>';
                tmColor.disabled = true;
                rpc('/cotizador/ajax/colores', { fabric_id: tmRef.value, system_id: (card.querySelector('.sel-system') || {}).value || null }).then(function (colors) {
                    var html = '<option value="">-- Seleccione color --</option>';
                    (colors || []).forEach(function (c) {
                        var off = c.available === false;
                        html += '<option value="' + esc(c.id) + '" data-code="' + esc(c.code || '') + '"' +
                            (off ? ' disabled' : '') + '>' + esc(c.name) + (off ? ' (sin stock)' : '') + '</option>';
                    });
                    tmColor.innerHTML = html;
                    tmColor.disabled = false;
                    if (selected != null) tmColor.value = String(selected);
                    syncColorUnique(card);
                });
            }
            function syncModalSesgo() {
                var row = ov.querySelector('#tm-sesgo-row');
                if (!row) return;
                var fb = fabricsById[tmRef.value] || {};
                row.classList.toggle('d-none', !fb.sesgable);
                if (!fb.sesgable) { var ss = ov.querySelector('#tm-sesgo'); if (ss) ss.value = ''; }
            }
            tmRef.addEventListener('change', function () { loadModalColors(null); syncModalSesgo(); });
            syncModalSesgo();
            if (editN && fSel.value) {
                var cSel = slotInp(slot, 'color_id');
                loadModalColors(cSel ? cSel.value : null);
            }

            ov.querySelector('.tm-cancel').addEventListener('click', function () { ov.remove(); });
            ov.addEventListener('click', function (e) { if (e.target === ov) ov.remove(); });
            ov.querySelector('.tm-ok').addEventListener('click', function () {
                if (!tmRef.value || !tmColor.value) {
                    ov.querySelector('.tm-error').innerHTML =
                        '<div class="alert alert-danger py-1 px-2">Seleccione la referencia y el color.</div>';
                    return;
                }
                fSel.value = tmRef.value;
                var cSel = slotInp(slot, 'color_id');
                if (cSel) { cSel.innerHTML = tmColor.innerHTML; cSel.value = tmColor.value; cSel.disabled = false; }
                if (coordSel) coordSel.value = (ov.querySelector('#tm-coord') || {}).value || '';
                if (sesgoSel) sesgoSel.value = (ov.querySelector('#tm-sesgo') || {}).value || '';
                if (lamasEl) lamasEl.value = (ov.querySelector('#tm-lamas') || {}).value || '';
                ov.remove();
                afterChange();
            });
        }

        function clearSlot(s) {
            var f = slotInp(s, 'fabric_id');
            var c = slotInp(s, 'color_id');
            if (f) f.value = '';
            if (c) { c.innerHTML = '<option value="">-- Seleccione referencia --</option>'; c.disabled = true; }
            ['coordinado_tela', 'sesgo_tela', 'lamas_tela'].forEach(function (base) {
                var el = slotInp(s, base);
                if (el) el.value = '';
            });
        }

        function deleteSlot(n) {
            // Compacta: cada tela posterior baja un slot (contigüidad).
            var pos = slots.findIndex(function (s) { return s.n === n; });
            for (var i = pos; i < slots.length - 1; i++) {
                var cur = slots[i], next = slots[i + 1];
                var fN = slotInp(next, 'fabric_id');
                if (!fN || !fN.value) break;
                var fC = slotInp(cur, 'fabric_id'), cC = slotInp(cur, 'color_id'), cN = slotInp(next, 'color_id');
                fC.value = fN.value;
                if (cC && cN) { cC.innerHTML = cN.innerHTML; cC.value = cN.value; cC.disabled = cN.disabled; }
                ['coordinado_tela', 'sesgo_tela', 'lamas_tela'].forEach(function (base) {
                    var eC = slotInp(cur, base), eN = slotInp(next, base);
                    if (eC && eN) eC.value = eN.value;
                });
                pos = i + 1;
            }
            clearSlot(slots[pos]);
            afterChange();
        }

        btnAdd.addEventListener('click', function () { openTelaModal(null); });
        resumen.addEventListener('click', function (e) {
            var item = e.target.closest('.tela-res-item');
            if (!item) return;
            var n = parseInt(item.getAttribute('data-n'), 10);
            if (e.target.closest('.tri-edit')) openTelaModal(n);
            else if (e.target.closest('.tri-del')) deleteSlot(n);
        });
        renderResumen();
    }

    // P19 (fórmula Best Fit): tabla de combinaciones válidas de Panel
    // Track según ancho, traslape y telos. Elegir una fila fija la cantidad
    // de lamas, la apertura y el ancho del telo.
    function lamasTableBlock(idx) {
        return '<div class="safra-row safra-field safra-lamas-block" data-field="lamas_table">' +
            '  <div class="safra-label"></div>' +
            '  <div class="safra-control">' +
            '    <button type="button" class="btn-lamas-table"><i class="fa fa-table"></i> Ver combinaciones posibles</button>' +
            '    <span class="safra-help">Según el ancho digitado; elija una fila para aplicar la combinación</span>' +
            '    <div class="lamas-table-wrap"></div>' +
            '  </div>' +
            '  <div></div>' +
            '</div>';
    }

    // La opción se busca por etiqueta: los valores del select cambian por
    // sistema (globales 'derecha'/'extremos'…, Panel Japonés usa los códigos
    // numéricos 1..5 del portal del cliente).
    var APERTURA_MAP = { unilateral_derecha: 'derecha', unilateral_izquierda: 'izquierda', centro: 'centro', extremos: 'extremos' };

    function selectByLabel(sel, keyword) {
        if (!sel || !keyword) return;
        for (var i = 0; i < sel.options.length; i++) {
            var txt = (sel.options[i].text || '').toLowerCase();
            if (txt.indexOf(keyword) !== -1) { sel.value = sel.options[i].value; return; }
        }
        sel.value = keyword; // respaldo: valor directo (opciones globales)
    }

    // Reunión 28-sep (fila 16): las fórmulas (combinaciones y máximo de
    // lamas) pueden usar cualquier campo de la línea por su código técnico:
    // se envían todos los valores de la persiana como {código: valor}.
    function camposLinea(card) {
        var suf = '_' + card.getAttribute('data-idx');
        var out = {};
        card.querySelectorAll('[name]').forEach(function (el) {
            var n = el.name || '';
            if (n.slice(-suf.length) !== suf || el.type === 'file') return;
            out[n.slice(0, -suf.length)] = el.type === 'checkbox' ? (el.checked ? 1 : 0) : el.value;
        });
        return out;
    }

    function refreshLamasTable(card, idx) {
        var wrap = card.querySelector('.lamas-table-wrap');
        if (!wrap) return;
        var w = parseFloat((card.querySelector('[name="width_' + idx + '"]') || {}).value) || 0;
        // 13-oct: la fórmula de combinaciones puede usar el alto (en develop
        // Centro cambia con 3 m); sin él la tabla salía vacía con un aviso
        // de «sin combinaciones» que no explicaba la causa.
        var hEl = card.querySelector('[name="height_' + idx + '"]');
        var h = hEl ? (parseFloat(hEl.value) || 0) : 1;
        if (!w || !h) {
            wrap.innerHTML = '<div class="alert alert-warning py-1 px-2 mt-1 mb-0">Digite el ancho y el alto para calcular las combinaciones.</div>';
            return;
        }
        var traslape = (card.querySelector('[name="tamano_traslape_' + idx + '"]') || {}).value || '';
        // Revisión 17-sep: con lamas digitadas, la tabla muestra SOLO las
        // configuraciones viables para esa cantidad (sin lamas, todas).
        var lamasVal = (card.querySelector('[name="quantity_lamas_' + idx + '"]') || {}).value || '';
        wrap.innerHTML = '<div class="text-muted small mt-1">Calculando…</div>';
        rpc('/cotizador/ajax/panel_lamas', { width: w, traslape: traslape, lamas: lamasVal || null, campos: camposLinea(card),
                                             system_id: (card.querySelector('.sel-system') || {}).value || null }).then(function (res) {
            // Compatibilidad: respuesta nueva {rows, rango} o lista simple.
            var rows = (res && res.rows) || (Array.isArray(res) ? res : []);
            if (!rows.length) {
                var detalle = '';
                if (res && res.rango) {
                    // El rango sale del mismo cálculo de la tabla (rieles y
                    // fórmulas) y, con telos digitados, es el de esa cantidad.
                    var rg = res.rango, m = function (v) { return v.toFixed(2).replace('.', ','); };
                    var tras = Math.round((res.traslape || 0.08) * 100);
                    if (rg.sin_riel) {
                        detalle = rg.telos
                            ? ' Con ' + rg.telos + ' telos no hay ninguna combinación posible con los rieles disponibles; pruebe con otra cantidad.'
                            : ' No hay combinaciones posibles con los rieles configurados.';
                    } else {
                        detalle = (rg.telos ? ' Para ' + rg.telos + ' telos, con traslape de ' : ' Con traslape de ') + tras +
                            ' cm, el ancho debe estar entre <b>' + m(rg.wmin) + ' m</b> y <b>' + m(rg.wmax) +
                            ' m</b> (cada telo debe quedar entre ' + m(rg.telo_min) + ' y ' + m(rg.telo_max) + ' m).';
                    }
                }
                var quien = lamasVal ? ('para ' + lamasVal + ' lamas con el ancho digitado') : 'para el ancho digitado';
                wrap.innerHTML = '<div class="alert alert-danger py-1 px-2 mt-1 mb-0">Sin configuraciones válidas ' + quien + '.' + detalle + '</div>';
                return;
            }
            // Mejoras Sprint 1.1 (21-oct, fila 16): «Elegir» en la primera
            // columna para que se vea sin desplazar la tabla.
            var html = '<div class="lamas-table-scroll"><table class="lamas-table">' +
                '<thead><tr><th></th><th>Telos</th><th>Riel (canales)</th><th>Izq + Der</th><th>Ancho telo</th><th>Apertura</th><th>Condición</th></tr></thead><tbody>';
            rows.forEach(function (r, i) {
                html += '<tr data-row="' + i + '" class="' + (r.codigo_condicion === 'riel_velcrado' ? 'velcrado' : '') + '">' +
                    '<td><button type="button" class="btn-lamas-pick" data-row="' + i + '">Elegir</button></td>' +
                    '<td>' + r.total_telos + '</td>' +
                    '<td>' + r.canales + '</td>' +
                    '<td>' + (r.telos_izquierda == null ? 'Libre' : r.telos_izquierda + ' + ' + r.telos_derecha) + '</td>' +
                    '<td>' + r.ancho_telo_cm.toFixed(2) + ' cm</td>' +
                    '<td>' + esc(r.tipo_apertura) + '</td>' +
                    '<td>' + esc(r.condicion_especial) + '</td>' +
                    '</tr>';
            });
            html += '</tbody></table></div>';
            wrap.innerHTML = html;
            wrap.querySelectorAll('.btn-lamas-pick').forEach(function (btn) {
                btn.addEventListener('click', function () {
                    var r = rows[parseInt(btn.getAttribute('data-row'), 10)];
                    var setVal = function (code, value) {
                        var el = card.querySelector('[name="' + code + '_' + idx + '"]');
                        if (el && value != null) el.value = value;
                    };
                    setVal('quantity_lamas', r.total_telos);
                    var apSel = card.querySelector('[name="apertura_' + idx + '"]');
                    selectByLabel(apSel, APERTURA_MAP[r.codigo_apertura] || r.codigo_apertura);
                    // El botón de la apertura elegida queda resaltado y las
                    // demás se re-evalúan para la nueva cantidad de telos.
                    var apStrip = card.querySelector('.opt-thumbs[data-for="apertura_' + idx + '"]');
                    if (apSel && apStrip) apStrip.querySelectorAll('.opt-thumb').forEach(function (t) {
                        t.classList.toggle('sel', t.getAttribute('data-value') === apSel.value);
                    });
                    if (apSel) apSel.dispatchEvent(new Event('change', { bubbles: true }));
                    restrictAperturaByCombos(card, idx);
                    // Fila 16 (09-oct): la combinación elegida fija su riel.
                    // Con la misma apertura puede haber varias (p. ej. 7 telos
                    // en riel 6 velcrado o en riel 7): manda la elegida.
                    card._combos = rows.filter(function (x) { return x.total_telos === r.total_telos; });
                    card._comboElegido = r;
                    restrictRiel(card, idx, true);
                    setVal('ancho_telo', r.ancho_telo_cm.toFixed(2) + ' cm');
                    wrap.querySelectorAll('tr.selected').forEach(function (tr) { tr.classList.remove('selected'); });
                    var tr = wrap.querySelector('tr[data-row="' + btn.getAttribute('data-row') + '"]');
                    if (tr) tr.classList.add('selected');
                    evalConditionals(card);
                    updateSummary(card);
                });
            });
        }).catch(function () {
            wrap.innerHTML = '<div class="alert alert-warning py-1 px-2 mt-1 mb-0">No fue posible calcular las combinaciones.</div>';
        });
    }

    // Bloque fijo: Producto + Ficha técnica + Disponibilidad + Precios
    // Orden de la sección FICHA TÉCNICA (después de Estructura, Motor y
    // Cabezal): antes de ella va el Mecanismo calculado.
    var SECCION_FICHA_SEQ = 70;
    function mecanismoBlock() {
        return '<div class="safra-row safra-field safra-mech" data-field="__mecanismo">' +
            '  <div class="safra-label">Mecanismo</div>' +
            '  <div class="safra-control"><div class="safra-producto pi-mech pi-mech-pend">' + MECH_PEND + '</div>' +
            '    <span class="safra-help">Se calcula con el ancho, el motor y el cabezal elegidos (tabla de estructura).</span></div>' +
            '  <div class="safra-price"></div>' +
            '</div>';
    }
    var MECH_PEND = 'Se calcula al completar las medidas';

    function productInfoBlock() {
        return '' +
            '<div class="safra-row"><div class="safra-label">Producto</div>' +
            '  <div class="safra-control"><div class="safra-producto pi-producto">&#8203;</div></div><div></div></div>' +
            '<div class="safra-row pi-ficharow d-none"><div class="safra-label"></div>' +
            '  <div class="safra-control"><div class="safra-ficha">' +
            '    <div class="ficha-img"><img class="pi-img is-placeholder" src="' + IMG_NOTFOUND + '" alt="Producto"/></div>' +
            '    <div><span class="ficha-badge">Ficha técnica Producto</span>' +
            '      <div class="ficha-data">' +
            '        <div><strong>Ancho mínimo:</strong> <span class="pi-wmin">—</span></div>' +
            '        <div><strong>Ancho máximo:</strong> <span class="pi-wmax">—</span></div>' +
            '        <div><strong>Alto mínimo:</strong> <span class="pi-hmin">—</span></div>' +
            '        <div><strong>Alto máximo:</strong> <span class="pi-hmax">—</span>' +
            '          <button type="button" class="pi-cuadro-btn d-none" title="Altos y pesos máximos con cada tubo" aria-label="Ver altos y pesos máximos con cada tubo">?</button></div>' +
            '      </div></div>' +
            '  </div></div><div></div></div>' +
            // Revisión cálculo de tubo (27-oct, error 6): cuadro de altos y
            // pesos máximos de cada tubo para estas medidas (botón «?»).
            '<div class="safra-row pi-cuadrorow d-none"><div class="safra-label"></div>' +
            '  <div class="safra-control"><div class="pi-cuadro"></div></div><div></div></div>' +
            '<div class="safra-row pi-warnrow d-none"><div class="safra-label"></div>' +
            '  <div class="safra-control"><div class="pi-warnings"></div></div><div></div></div>' +
            // Acta del 30-oct (Tubo, punto 8): mensajes de las reglas de la
            // ficha técnica en Validaciones (p. ej. el tubo sin existencias).
            '<div class="safra-row pi-avisosrow d-none"><div class="safra-label"></div>' +
            '  <div class="safra-control"><div class="pi-avisos-ficha safra-warn"></div></div><div></div></div>';
    }

    // Disponibilidad y precios: al final de la persiana, después de todo
    // lo que los afecta (Sprint 1.3).
    function priceInfoBlock() {
        return '' +
            '<div class="safra-row pi-availrow d-none"><div class="safra-label">Disponibilidad</div>' +
            '  <div class="safra-control safra-availability pi-avail">Disponible</div><div></div></div>' +
            '<div class="safra-row pi-pricerow d-none"><div class="safra-label">Precio Base</div>' +
            '  <div class="safra-control"><small class="pi-precio-detalle text-muted"></small></div>' +
            '  <div class="safra-price pi-base">$ 0</div></div>' +
            '<div class="safra-row pi-discrow d-none"><div class="safra-label">Precio con Descuento</div>' +
            '  <div class="safra-control"><span class="discount-badge pi-discbadge">Descuento 0 %</span></div>' +
            '  <div class="safra-price pi-telaneto">$ 0</div></div>' +
            // 19-nov (Safra): Precio Base y Precio con Descuento son los de la
            // tela; el total de la persiana (tela + accesorios) va aparte.
            // 19-nov (Safra): lo que cobra sin campo propio (recargo por tubo,
            // motor ensamblado…), cada uno en su renglón antes del total.
            '<div class="pi-sincampo"></div>' +
            '<div class="safra-row pi-totalrow d-none"><div class="safra-label">Total de la persiana</div>' +
            '  <div class="safra-control"><small class="pi-totalnota text-muted"></small></div>' +
            '  <div class="safra-price pi-final">$ 0</div></div>' +
            '<div class="safra-row pi-desgloserow d-none"><div class="safra-label"></div>' +
            '  <div class="safra-control pi-desglose"></div><div></div></div>';
    }

    function renderConfig(config, idx) {
        var fields = config.fields || [];
        // P19: los sistemas Panel/Riel con tabla de lamas (tienen Tamaño del
        // Traslape configurado) muestran la tabla de combinaciones.
        var hasLamasTable = fields.some(function (f) { return f.code === 'tamano_traslape'; });
        // Separadores de la hoja «Matriz Unificada»: título cada vez que
        // cambia la sección; la ficha técnica / disponibilidad / precios van
        // justo después de la sección TELA (como en la matriz).
        // Sin tabla de estructura (p. ej. paneles), no hay mecanismo que calcular.
        // Sprint 1.3 (filas 63-67, reunión 17-sep): Producto y Ficha técnica
        // van en la sección FICHA TÉCNICA, después de Motor y Cabezal (de los
        // que depende el cálculo), seguidos del Mecanismo calculado.
        var fichaHtml = productInfoBlock() + (config.has_structure ? mecanismoBlock() : '');
        var html = '', prevSection = null, lockNotePlaced = false, mechPlaced = false;
        // Revisión 17-sep (bloqueo de flujo): lo que viene DESPUÉS de la
        // sección TELA se deshabilita hasta que la tela esté completa.
        var telaSeq = null;
        fields.forEach(function (f) { if (f.section_code === 'tela') telaSeq = f.section_seq; });
        fields.forEach(function (f) {
            f._flowlock = telaSeq !== null && f.section_seq > telaSeq;
            // Revisión 17-sep (#19): la cantidad de lamas la calcula la
            // fórmula del máximo — el campo queda de solo lectura.
            if (f.code === 'quantity_lamas' && config.max_lamas) {
                f.max_lamas = true;
                f.max_lamas_texto = config.max_lamas_texto || '';
            }
            if (f.code === 'lamas_tela_1' && config.max_lamas && config.sin_tela) f.lamas_lista = true;
            if (f.section_code !== prevSection) {
                // Reunión 28-sep (fila 70): el Mecanismo es un cálculo que se
                // muestra en la Ficha técnica, después de Motor y Cabezal
                // (de los que depende). Sin campos propios de Ficha técnica
                // en el sistema, la sección se abre igual para mostrarlo.
                if (!mechPlaced && f.section_seq > SECCION_FICHA_SEQ) {
                    html += '<h3 class="safra-section-title safra-section-ficha">FICHA TÉCNICA</h3>' + fichaHtml;
                    mechPlaced = true;
                }
                if (prevSection === 'tela' && !lockNotePlaced) {
                    html += '<div class="flow-lock-note d-none"><i class="fa fa-lock"></i> ' + FLOW_LOCK_TELA + '</div>';
                    lockNotePlaced = true;
                }
                if (f.section) html += '<h3 class="safra-section-title' +
                    (f.section_code === 'ficha' ? ' safra-section-ficha' : '') + '">' + esc(f.section) + '</h3>';
                if (f.section_code === 'ficha' && !mechPlaced) {
                    html += fichaHtml;
                    mechPlaced = true;
                }
                prevSection = f.section_code;
            }
            var htmlF = renderField(f, idx);
            // Puntos 10-11: bloque de subida (archivo con formato de
            // aprobación + comentario) justo debajo del selector de diseño.
            if (f.code === 'custom_design') htmlF += designUploadBlock(idx, f.flag);
            // P19: tabla de combinaciones bajo Cantidad de Lamas.
            // Reunión 24-sep (comentario I23): el orden es Cantidad de
            // Lamas -> Tamaño del Traslape -> Ver combinaciones posibles —
            // la tabla se calcula CON el traslape, así que va después de él.
            if (f.code === 'tamano_traslape' && hasLamasTable) htmlF += lamasTableBlock(idx);
            html += htmlF;
        });
        if (!mechPlaced) html += '<h3 class="safra-section-title safra-section-ficha">FICHA TÉCNICA</h3>' + fichaHtml;
        html += priceInfoBlock();
        // Comentarios (Safra Express pasó a nivel de pedido, revisión sprint 1).
        // Sprint 1.5 (fila 121): si el sistema tiene el campo del catálogo,
        // va en OTRAS OPCIONES y no se repite aquí.
        // Ajustes 22-oct (fila 121): si el sistema tiene el campo pero está
        // restringido a un grupo, el usuario fuera del grupo no lo ve.
        if (config.comentarios_libres && !fields.some(function (f) { return f.code === 'description'; })) {
            html +=
                '<div class="safra-row"><div class="safra-label">Comentarios</div>' +
                '  <div class="safra-control"><textarea name="description_' + idx + '" class="form-control" rows="2"></textarea></div><div></div></div>';
        }
        return html;
    }

    function buildLineHtml(idx) {
        // Tarjeta colapsable (hoja 1 / F134): encabezado con resumen y
        // acciones; el sistema arranca SIN valor por defecto (F3).
        return [
            '<div class="safra-line" data-idx="' + idx + '">',
            '  <div class="line-header" role="button" tabindex="0" title="Mostrar / ocultar esta línea">',
            '    <span class="line-caret" aria-hidden="true"></span>',
            '    <span class="line-title">Línea <span class="line-number"></span></span>',
            '    <span class="line-summary"></span>',
            '    <span class="line-actions">',
            '      <button type="button" class="btn-line btn-duplicate-line" title="Duplicar esta línea"><i class="fa fa-copy"></i> Duplicar</button>',
            '      <button type="button" class="btn-line btn-remove-line" title="Eliminar esta línea"><i class="fa fa-trash"></i></button>',
            '    </span>',
            '  </div>',
            '  <div class="line-content">',
            '    <div class="safra-row req"><div class="safra-label">Sistema</div>',
            '      <div class="safra-control"><select name="system_id_' + idx + '" class="form-select sel-system" required>' + buildSystemOptions('') + '</select></div><div></div>',
            '    </div>',
            '    <div class="line-body"><div class="safra-empty">Seleccione un sistema para configurar la línea.</div></div>',
            // Fase 5.4b (hoja 1): al terminar la persiana, Guardar la valida
            // y la colapsa; los errores salen aquí mismo.
            '    <div class="line-errors"></div>',
            '    <div class="line-footer">',
            '      <button type="button" class="btn-safra btn-save-line"><i class="fa fa-check"></i> Guardar línea</button>',
            '    </div>',
            '  </div>',
            '</div>',
        ].join('\n');
    }

    // Fase 5.4b: valida SOLO esta persiana contra el motor del servidor
    // (remapeando sus campos al índice 0, que es lo que espera el parser).
    var PEDIDO_CAMPOS = ['safra_express', 'es_exportacion', 'requiere_verificacion',
                         'verificacion_observaciones'];

    function cardData(card) {
        var idx = card.getAttribute('data-idx');
        var suffix = new RegExp('_' + idx + '$');
        var data = {};
        new FormData(document.getElementById('safra-quoter-form')).forEach(function (value, key) {
            if (value instanceof File) return;
            if (suffix.test(key)) data[key.replace(suffix, '_0')] = value;
            // Sprint 1.6: lo marcado para todo el pedido (la verificación
            // de fabricación vuelve advertencias las restricciones).
            else if (PEDIDO_CAMPOS.indexOf(key) !== -1) data[key] = value;
        });
        // El cliente que eligió el asesor: las reglas de exhibición suman
        // el descuento que ya tiene la tela para ese cliente.
        var cliente = document.getElementById('safra-cliente-id');
        if (cliente && cliente.value) data.cliente_id = cliente.value;
        return data;
    }

    function validateCard(card, done) {
        var data = cardData(card);
        // Validación de UNA línea: sin reglas cruzadas del pedido (el
        // alineado/secuencias/canales se validan al finalizar).
        data.single = 1;
        rpc('/cotizador/ajax/validar', data).then(function (issues) {
            done(issues || []);
        }).catch(function () { done([]); });
    }

    // Sprint 1.7: reglas «Al digitar un campo» (Configuración > Validaciones).
    // El mensaje sale debajo del campo que la dispara y se quita cuando la
    // regla deja de cumplirse.
    var SEV_ALERT = { error: 'danger', warning: 'warning', info: 'info' };

    // conEnlace (reunión 02-dic): el mensaje con campo lleva a ese campo.
    function alertasPorSeveridad(issues, texto, conEnlace) {
        return ['error', 'warning', 'info'].map(function (sev) {
            var items = issues.filter(function (i) { return (SEV_ALERT[i.severity] ? i.severity : 'warning') === sev; });
            if (!items.length) return '';
            return '<div class="alert alert-' + SEV_ALERT[sev] + '"><ul class="mb-0">' +
                items.map(function (i) {
                    var t = texto ? texto(i) : i.message;
                    // 'pedido': el enlace busca la persiana por su número;
                    // en la persiana misma ('persiana') no hace falta.
                    return '<li>' + (conEnlace && i.campo ? enlaceCampo(t, i.campo, conEnlace === 'pedido' ? i.line : 0, i.message) : esc(t)) + '</li>';
                }).join('') +
                '</ul></div>';
        }).join('');
    }

    function checkCampoRules(card, target) {
        var campos = (card._safraConfig || {}).reglas_campo || [];
        var row = target && target.closest && target.closest('.safra-field[data-field]');
        if (!row || campos.indexOf(row.getAttribute('data-field')) === -1) return;
        clearTimeout(row._reglaTimer);
        row._reglaTimer = setTimeout(function () {
            var data = cardData(card);
            data.campo = row.getAttribute('data-field');
            rpc('/cotizador/ajax/validar_campo', data).then(function (issues) {
                var box = row.querySelector('.campo-reglas');
                if (!box) {
                    box = document.createElement('div');
                    box.className = 'campo-reglas';
                    (row.querySelector('.safra-control') || row).appendChild(box);
                }
                box.innerHTML = alertasPorSeveridad(issues || []);
            }).catch(function () {});
        }, 250);
    }

    // Reunión 02-dic: el mensaje de error lleva al campo que hay que
    // corregir (abre la persiana si está recogida, baja hasta el campo, lo
    // marca en rojo hasta que se cambie y le pone el cursor). Devuelve false
    // si el campo no está a la vista (entonces solo baja a la persiana).
    function irACampo(card, code, mensaje) {
        if (!card) return false;
        card.classList.remove('collapsed');
        var wrap = code && card.querySelector('.safra-field[data-field="' + code + '"]');
        if (!wrap || wrap.classList.contains('d-none') || wrap.classList.contains('tela-hidden')) {
            card.scrollIntoView({ behavior: 'smooth', block: 'start' });
            return false;
        }
        marcarCampoError(wrap, mensaje);
        wrap.scrollIntoView({ behavior: 'smooth', block: 'center' });
        var ctl = wrap.querySelector('input:not([type="hidden"]), select, textarea');
        if (ctl) {
            try { ctl.focus({ preventScroll: true }); } catch (e) { /* navegador viejo */ }
        }
        return true;
    }

    // Con mensaje, lo deja debajo del campo para leerlo sin volver abajo.
    function marcarCampoError(wrap, mensaje) {
        wrap.classList.add('safra-campo-error');
        var msg = wrap.querySelector('.safra-campo-msg');
        if (mensaje) {
            if (!msg) {
                msg = document.createElement('div');
                msg.className = 'safra-campo-msg';
                (wrap.querySelector('.safra-control') || wrap).appendChild(msg);
            }
            msg.textContent = mensaje;
        }
        // 03-dic: el error de una validación se puede corregir en otro campo
        // de la persiana (p. ej. V_DISENO_SELECCION, al marcar «Imagen de
        // 123RF»): con mensaje, la marca se quita al cambiar cualquier campo
        // de la persiana; un obligatorio vacío, al llenar ese campo.
        var donde = (mensaje && wrap.closest('.safra-line')) || wrap;
        if (wrap._quitaError) {
            if (wrap._quitaDonde === donde) return;
            wrap._quitaDonde.removeEventListener('change', wrap._quitaError);
            wrap._quitaDonde.removeEventListener('input', wrap._quitaError);
        }
        wrap._quitaDonde = donde;
        wrap._quitaError = function () {
            wrap.classList.remove('safra-campo-error');
            var m = wrap.querySelector('.safra-campo-msg');
            if (m) m.remove();
            wrap._quitaDonde.removeEventListener('change', wrap._quitaError);
            wrap._quitaDonde.removeEventListener('input', wrap._quitaError);
            wrap._quitaError = null;
            wrap._quitaDonde = null;
        };
        donde.addEventListener('change', wrap._quitaError);
        donde.addEventListener('input', wrap._quitaError);
    }

    // Antes de revisar otra vez la persiana o el pedido se quitan las marcas
    // anteriores: solo quedan las de los errores que sigan.
    function limpiarMarcasCampo(raiz) {
        raiz.querySelectorAll('.safra-campo-error').forEach(function (w) {
            if (w._quitaError) { w._quitaError(); return; }
            w.classList.remove('safra-campo-error');
            var m = w.querySelector('.safra-campo-msg');
            if (m) m.remove();
        });
    }

    // Enlace de un mensaje al campo (o a la persiana, sin campo).
    function enlaceCampo(texto, code, line, mensaje) {
        return '<a href="#" class="safra-ir-campo" data-campo="' + esc(code || '') + '"' +
            (line ? ' data-line="' + esc(line) + '"' : '') +
            (mensaje ? ' data-msg="' + esc(mensaje) + '"' : '') + '>' + esc(texto) + '</a>';
    }

    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('.safra-ir-campo');
        if (!a) return;
        e.preventDefault();
        var line = parseInt(a.getAttribute('data-line') || '0', 10);
        var card = line ? document.querySelectorAll('#safra-quoter-form .safra-line')[line - 1]
                        : a.closest('.safra-line');
        var ov = document.getElementById('safra-issues-overlay');
        if (ov && ov.contains(a)) ov.classList.remove('open');
        irACampo(card, a.getAttribute('data-campo'), a.getAttribute('data-msg') || '');
    });

    function saveLine(card) {
        var box = card.querySelector('.line-errors');
        limpiarMarcasCampo(card);
        // Requeridos básicos primero (mismo criterio del navegador)
        var missing = [];
        card.querySelectorAll('[required]').forEach(function (el) {
            var wrap = el.closest('.safra-field');
            var hidden = wrap && (wrap.classList.contains('d-none') || wrap.classList.contains('tela-hidden'));
            if (!hidden && !el.value) {
                var label = wrap && wrap.querySelector('.safra-label');
                missing.push({ texto: label ? label.textContent.trim() : el.name,
                               code: wrap && wrap.getAttribute('data-field') });
                if (wrap) marcarCampoError(wrap);
            }
        });
        if (missing.length) {
            box.innerHTML = '<div class="alert alert-danger">Complete los campos: ' +
                missing.map(function (m) { return m.code ? enlaceCampo(m.texto, m.code) : esc(m.texto); }).join(', ') +
                '</div>';
            if (!irACampo(card, missing[0].code)) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
            return;
        }
        validateCard(card, function (issues) {
            var errors = issues.filter(function (i) { return i.severity === 'error'; });
            box.innerHTML = alertasPorSeveridad(issues, null, 'persiana');
            if (errors.length) {
                var conCampo = errors.filter(function (i) { return i.campo; })[0];
                if (!conCampo || !irACampo(card, conCampo.campo, conCampo.message)) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
                return;
            }
            card.classList.add('line-saved');
            card.classList.add('collapsed');
            updateSummary(card);
            showNextPrompt(card);
            // «Guardar línea» también guarda el
            // avance del pedido (antes solo cerraba la persiana en pantalla).
            guardarAvance(document.getElementById('safra-quoter-form'));
        });
    }

    // «…debe agregarla al pedido y preguntar» (hoja 1): tras guardar una
    // persiana se ofrece seguir agregando o finalizar el pedido.
    function showNextPrompt(card) {
        var old = document.getElementById('line-next-prompt');
        if (old) old.remove();
        var bar = document.createElement('div');
        bar.id = 'line-next-prompt';
        // Sprint 1.7: la línea guardada se recoge; sus advertencias e
        // informaciones siguen a la vista en esta barra.
        var avisos = card.querySelector('.line-errors');
        bar.innerHTML = (avisos && avisos.innerHTML ? '<div class="np-avisos">' + avisos.innerHTML + '</div>' : '') +
            '<span>Línea guardada. ¿Qué desea hacer?</span>' +
            '<button type="button" class="btn-safra-light" id="np-add"><i class="fa fa-plus"></i> Agregar otra línea</button>' +
            '<button type="button" class="btn-safra" id="np-finish"><i class="fa fa-paper-plane"></i> Finalizar pedido</button>';
        card.parentNode.insertBefore(bar, card.nextSibling);
        bar.querySelector('#np-add').addEventListener('click', function () { bar.remove(); addLine(); });
        bar.querySelector('#np-finish').addEventListener('click', function () {
            bar.remove();
            validateAndSubmit(document.getElementById('safra-quoter-form'));
        });
        bar.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function updateSummary(card) {
        var idx = card.getAttribute('data-idx');
        var el = card.querySelector('.line-summary');
        if (!el) return;
        var parts = [];
        var sysSel = card.querySelector('.sel-system');
        if (sysSel && sysSel.value) parts.push((sysSel.options[sysSel.selectedIndex] || {}).text || '');
        // Reunión 09-oct (fila 20): el encabezado muestra todas las telas
        // de la persiana (las dos de un 2 en 1, o las adicionales).
        var telas = [];
        ['', '_2', '_3', '_4', '_5'].forEach(function (suf) {
            var f = card.querySelector('[name="fabric_id' + suf + '_' + idx + '"]');
            var c = card.querySelector('[name="color_id' + suf + '_' + idx + '"]');
            if (!f || !f.value) return;
            var tela = (f.options[f.selectedIndex] || {}).text || '';
            if (c && c.value) tela += ' ' + ((c.options[c.selectedIndex] || {}).text || '');
            telas.push(tela);
        });
        if (telas.length) parts.push(telas.join(' + '));
        var w = card.querySelector('[name="width_' + idx + '"]');
        var h = card.querySelector('[name="height_' + idx + '"]');
        if (w && w.value && h && h.value) parts.push(w.value + ' × ' + h.value + ' m');
        var pf = card.querySelector('.pi-final');
        if (pf && parseFloat(pf.dataset.price || 0)) parts.push(money(parseFloat(pf.dataset.price)));
        // OBS REU GENERALES 11-sep: que salga la secuencia de cada persiana
        // en el encabezado (nombre + soportes asignados por el configurador).
        var seqName = fieldValue(card, 'sequence_name');
        var izq = fieldValue(card, 'soporte_izq');
        var der = fieldValue(card, 'soporte_der');
        if (seqName || izq || der) {
            var seq = 'Sec. ' + (seqName || 'sin nombre');
            if (izq || der) seq += ' [' + (izq || '·') + ' | ' + (der || '·') + ']';
            parts.push(seq);
        }
        el.textContent = parts.filter(Boolean).join(' · ');
    }

    // Hallazgo R-082: cantidad de persianas de la línea (mínimo 1).
    function cantidadLinea(card) {
        var el = card.querySelector('[name="quantity_' + card.getAttribute('data-idx') + '"]');
        var n = el ? parseInt(el.value, 10) : 1;
        return n > 0 ? n : 1;
    }
    // Los valores de cada campo, por la cantidad de la línea.
    function porCantidad(valores, cant) {
        var res = {};
        Object.keys(valores || {}).forEach(function (k) {
            res[k] = valores[k] ? Math.round(valores[k]) * cant : valores[k];
        });
        return res;
    }

    function updateLineNumbers() {
        document.querySelectorAll('#lines-container .safra-line').forEach(function (c, n) {
            var el = c.querySelector('.line-number');
            if (el) el.textContent = n + 1;
        });
    }
    function expressFactor() {
        var form = document.getElementById('safra-quoter-form');
        var chk = form && form.querySelector('[name="safra_express"]');
        var pct = parseFloat(form && form.getAttribute('data-express-pct')) || 0;
        return chk && chk.checked ? 1 + pct / 100 : 1;
    }

    function updateTotal() {
        var subtotal = 0;
        document.querySelectorAll('.pi-final').forEach(function (el) { subtotal += parseFloat(el.dataset.price || 0); });
        // Sprint 1.6 (fila 126): la exportación no lleva IVA.
        var exp = document.querySelector('#safra-quoter-form [name="es_exportacion"]');
        var iva = exp && exp.checked ? 0 : subtotal * 0.19;
        var ivaLbl = document.getElementById('total-iva-lbl');
        if (ivaLbl) ivaLbl.textContent = exp && exp.checked ? 'Impuestos (exportación, sin IVA):' : 'Impuestos (IVA 19%):';
        var set = function (sel, val) { var e = document.querySelector(sel); if (e) e.textContent = money(val); };
        set('#total-subtotal', subtotal);
        set('#total-iva', iva);
        set('#total-grand', subtotal + iva);
        var pf = document.getElementById('total-grand');
        if (pf) pf.dataset.price = subtotal + iva;
        // Safra (17-dic, despacho 1.2): lo que suma Safra Express (ya va en el subtotal).
        var factor = expressFactor();
        var expRow = document.getElementById('total-express-row');
        if (expRow) {
            expRow.classList.toggle('d-none', factor === 1);
            set('#total-express', factor === 1 ? 0 : Math.round(subtotal - subtotal / factor));
        }
        // El bloque de despacho recalcula el flete con el subtotal.
        document.dispatchEvent(new CustomEvent('safra:total', { detail: { subtotal: subtotal } }));
    }

    function fieldValue(card, code) {
        var idx = card.getAttribute('data-idx');
        var el = card.querySelector('[name="' + code + '_' + idx + '"]');
        if (!el) return '';
        if (el.type === 'checkbox') return el.checked ? '1' : '';
        return el.value;
    }

    // depends_value admite lista separada por comas; prefijo '!' = ninguno
    // de la lista; vacío = cualquier valor. Sprint 1.4: «ref:CÓDIGO» se
    // cumple si la opción elegida es de esa referencia (campos de
    // Referencias por categoría, p. ej. el Tipo de Cenefa).
    function dependsMatch(actual, depVal, ref, eti) {
        actual = String(actual == null ? '' : actual);
        if (depVal == null || depVal === '') return actual !== '' && actual !== '0';
        var negado = depVal.charAt(0) === '!';
        var hit = (negado ? depVal.slice(1) : depVal).split(',').some(function (v) {
            v = v.trim();
            if (v === 'not-selected') return actual === '';
            if (v.indexOf('ref:') === 0) return !!ref && actual !== '' && v.slice(4) === ref;
            // Ajustes 20-oct (fila 94): por la etiqueta de la opción elegida.
            if (v.indexOf('eti:') === 0) return !!eti && actual !== '' && normaliza(v.slice(4)).trim() === normaliza(eti).trim();
            return v === actual;
        });
        return negado ? !hit : hit;
    }

    // Dependencias de una opción: la de «Solo con el campo» y, si tiene, la
    // segunda (tarea 13104, punto 4: p. ej. Bastón con la apertura 1 o 2 y
    // sin motor). Se cumplen las dos.
    function opcionDependeOk(card, op) {
        var ok = [['data-dep-field', 'data-dep-value'], ['data-dep2-field', 'data-dep2-value']].every(function (par) {
            var campo = op.getAttribute(par[0]);
            return !campo || dependsMatch(fieldValue(card, campo), op.getAttribute(par[1]),
                                          fieldRef(card, campo), fieldEti(card, campo));
        });
        // Hallazgo R-034: las condiciones de la línea de Referencias.
        var conds = op.getAttribute('data-conds');
        if (ok && conds) {
            try { conds = JSON.parse(conds); } catch (e) { conds = []; }
            ok = conds.every(function (c) {
                return dependsMatch(fieldValue(card, c[0]), c[1], fieldRef(card, c[0]), fieldEti(card, c[0]));
            });
        }
        return ok;
    }

    // Código de la referencia de la opción elegida en un campo (o '').
    function fieldRef(card, code) {
        var o = selectedOption(card, code);
        return (o && o.getAttribute('data-ref')) || '';
    }

    // Etiqueta de la opción elegida en un campo (o '').
    function fieldEti(card, code) {
        var o = selectedOption(card, code);
        return (o && (o.getAttribute('data-eti') || o.text)) || '';
    }

    // ---- Fase 5.4a: dependencias inteligentes (obs f55/f58-f60/f93/f96/f113) ----
    function normaliza(s) {
        return String(s || '').toLowerCase()
            .normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    }

    function selectedOption(card, code) {
        var idx = card.getAttribute('data-idx');
        var sel = card.querySelector('select[name="' + code + '_' + idx + '"]');
        if (!sel || !sel.value) return null;
        return sel.options[sel.selectedIndex] || null;
    }

    // Rellena un select preservando el valor actual si sigue disponible.
    function fillSelect(sel, labels, placeholder) {
        var current = sel.value;
        var html = '<option value="">' + esc(placeholder) + '</option>';
        labels.forEach(function (l) { html += opt(l, l, l === current); });
        sel.innerHTML = html;
        if (labels.indexOf(current) === -1) sel.value = '';
    }

    // Telas elegidas en todo el pedido, en orden de las persianas. Con
    // `conColor` cada una va como «Referencia Color» (Tela de Cenefa, fila
    // 90 del Sprint 1.4); sin él, solo la referencia (Tela Cabezal Forrado).
    // Hallazgo R-083: con `card`, solo las telas de esa persiana.
    function telasDelPedido(conColor, card) {
        var labels = [];
        (card || document.getElementById('lines-container') || document)
            .querySelectorAll(card ? '.sel-fabric' : '.safra-line .sel-fabric').forEach(function (f) {
            if (!f.value) return;
            var label = f.options[f.selectedIndex] && f.options[f.selectedIndex].text;
            if (!label) return;
            if (conColor) {
                var line = f.closest('.safra-line');
                var target = f.getAttribute('data-color-target');
                var c = line && target && line.querySelector('select[name="' + target + '_' + line.getAttribute('data-idx') + '"]');
                var color = c && c.value && c.options[c.selectedIndex] ? c.options[c.selectedIndex].text : '';
                if (color) label += ' ' + color;
            }
            if (labels.indexOf(label) === -1) labels.push(label);
        });
        return labels;
    }

    function smartDependencies(card) {
        var idx = card.getAttribute('data-idx');

        // (f60/f93, fila 90) Telas elegidas en el pedido: Tela Cabezal
        // Forrado solo la referencia; Tela de Cenefa referencia y color
        // (Catálogo de campos, «Opciones: telas elegidas»).
        card.querySelectorAll('.sel-telas-pedido').forEach(function (sel) {
            var de = sel.getAttribute('data-telas-de') || 'color';
            var labels = telasDelPedido(de.indexOf('referencia') !== 0,
                                        de === 'referencia' || de === 'color_linea' ? card : null);
            fillSelect(sel, labels, labels.length ? '-- Seleccione la tela --' : '-- Elija primero la tela de la persiana --');
            // Sprint 1.3 (fila 62) y 1.4 (fila 90): al habilitarse, la tela
            // del forrado arranca con la primera del pedido (se puede
            // cambiar). Solo si el campo está a la vista: oculto no debe
            // viajar con valor.
            // Barrido de la matriz (4-nov): si el cliente deja a propósito
            // «Seleccione la tela», queda vacío (no se vuelve a llenar) y
            // la regla de Validaciones lo pide; al ocultarse y volver a
            // aparecer, arranca otra vez con la primera.
            if (!sel._telaVaciaEscucha) {
                sel._telaVaciaEscucha = true;
                // «input» llega antes que «change» y ya recalcula el
                // formulario: hay que anotarlo en los dos.
                var anotar = function () { sel.dataset.vaciaElegida = sel.value ? '' : '1'; };
                sel.addEventListener('input', anotar);
                sel.addEventListener('change', anotar);
            }
            var wrap = sel.closest('.safra-field');
            var visible = wrap && !wrap.classList.contains('d-none');
            if (!visible) sel.dataset.vaciaElegida = '';
            if (!sel.value && labels.length && visible && sel.dataset.vaciaElegida !== '1') {
                sel.value = labels[0];
            }
        });

        // (f58/f96/f113) Colores de cabezal/cenefa/cordón: solo los
        // coordinados escogidos en la persiana. Sin coordinado elegido se
        // ofrecen todos (no bloquear).
        var coordinados = [];
        card.querySelectorAll('select[name^="coordinado"]').forEach(function (c) {
            if (c.name.indexOf('_' + idx) === -1 || !c.value) return;
            var label = c.options[c.selectedIndex] && c.options[c.selectedIndex].text;
            if (label) coordinados.push(normaliza(label));
        });
        ['color_cabezal', 'color_cenefa', 'color_cordon'].forEach(function (code) {
            var sel = card.querySelector('select[name="' + code + '_' + idx + '"]');
            if (!sel) return;
            Array.prototype.forEach.call(sel.options, function (o) {
                if (!o.value) { o.hidden = false; return; }
                var visible = !coordinados.length || coordinados.some(function (k) {
                    return normaliza(o.text).indexOf(k) !== -1;
                });
                o.hidden = !visible;
                o.disabled = !visible;
                if (!visible && o.selected) sel.value = '';
            });
        });

        // (f59) ¿Cabezal Forrado?: solo si hay cabezal elegido y permite
        // forrado (U_Forrado del producto; opciones sin dato = permitido).
        var wrapForrado = card.querySelector('.safra-field[data-field="cabezal_forrado"]');
        if (wrapForrado && !wrapForrado.classList.contains('d-none')) {
            var optCabezal = selectedOption(card, 'cabezal_tipo');
            var permite = optCabezal && optCabezal.getAttribute('data-forrado') !== '0';
            wrapForrado.classList.toggle('d-none', !permite);
        }
        // Sprint 1.4 (fila 89): ¿Cenefa forrada? solo si la cenefa elegida
        // permite forrar (U_Forrado del producto). Con las opciones de
        // catálogo (sin referencias de cenefa) manda la dependencia.
        var wrapCenefaForrada = card.querySelector('.safra-field[data-field="cenefa_lined"]');
        if (wrapCenefaForrada && !wrapCenefaForrada.classList.contains('d-none')) {
            var optCenefa = selectedOption(card, 'cenefa_panel');
            if (optCenefa && optCenefa.hasAttribute('data-forrado') &&
                    optCenefa.getAttribute('data-forrado') !== '1') {
                wrapCenefaForrada.classList.add('d-none');
                // Oculta no debe quedar marcada (la Tela de Cenefa depende de ella).
                var chk = wrapCenefaForrada.querySelector('input[type="checkbox"]');
                if (chk && chk.checked) {
                    chk.checked = false;
                    var tg = chk.closest('.safra-toggle');
                    if (tg) {
                        tg.classList.remove('on');
                        var txt = tg.querySelector('.safra-toggle-text');
                        if (txt) txt.textContent = 'No';
                    }
                    evalConditionals(card);
                }
            }
        }

        // (f55) ¿Requiere Cargador?: si el motor viene del maestro, manda su
        // U_Requiere cargador (los motores de catálogo conservan la lógica
        // de kits existente).
        var wrapCargador = card.querySelector('.safra-field[data-field="requires_charger"]');
        if (wrapCargador && !wrapCargador.classList.contains('d-none')) {
            var optMotor = selectedOption(card, 'motor');
            if (optMotor && optMotor.hasAttribute('data-cargador')) {
                wrapCargador.classList.toggle('d-none', optMotor.getAttribute('data-cargador') !== '1');
            }
        }
    }

    // Revisión 17-sep: lo que no se repite es la COMBINACIÓN referencia +
    // color — la misma referencia con colores distintos sí se permite (p.
    // ej. un panel que combina dos colores del mismo blackout).
    function syncColorUnique(card) {
        // Reunión 24-sep: sin la regla V_TELAS_REPETIDAS activa no se
        // filtra nada — el cliente puede repetir referencia y color.
        if (!(card._safraConfig || {}).dup_pairs) return;
        var idx = card.getAttribute('data-idx');
        var slots = [];
        ['', '_2', '_3', '_4', '_5'].forEach(function (sfx) {
            var f = card.querySelector('select[name="fabric_id' + sfx + '_' + idx + '"]');
            var c = card.querySelector('select[name="color_id' + sfx + '_' + idx + '"]');
            if (f && c) slots.push({ f: f, c: c });
        });
        if (slots.length < 2) return;
        var pairs = slots.map(function (s) { return s.f.value && s.c.value ? s.f.value + '|' + s.c.value : null; });
        slots.forEach(function (s, i) {
            if (!s.f.value) return;
            var others = pairs.filter(function (p, j) { return j !== i && p; });
            Array.prototype.forEach.call(s.c.options, function (op) {
                if (!op.value) return;
                var blocked = others.indexOf(s.f.value + '|' + op.value) !== -1;
                op.hidden = blocked;
                if (blocked) op.disabled = true;
                else if (op.textContent.indexOf('(sin stock)') === -1) op.disabled = false;
            });
        });
        // El modal de tela adicional también respeta la combinación usada.
        var ov = document.getElementById('safra-tela-overlay');
        if (ov) {
            var tmRef = ov.querySelector('#tm-ref'), tmColor = ov.querySelector('#tm-color');
            if (tmRef && tmColor && tmRef.value) {
                var used = pairs.filter(Boolean);
                Array.prototype.forEach.call(tmColor.options, function (op) {
                    if (!op.value) return;
                    var blocked = used.indexOf(tmRef.value + '|' + op.value) !== -1;
                    op.hidden = blocked;
                    if (blocked) op.disabled = true;
                });
            }
        }
    }

    // Revisión 17-sep: las secciones posteriores a TELA solo se habilitan
    // cuando la tela quedó completa (referencia + color elegidos, es decir,
    // con disponibilidad — los agotados no se pueden elegir).
    // Revisión 30-oct: tampoco se sigue si la persiana no se puede fabricar
    // con esa tela y esas medidas.
    var FLOW_LOCK_TELA = 'Complete la tela (referencia y color disponibles) para habilitar el resto de la configuración.';
    var FLOW_LOCK_CORTE = 'La persiana no se puede fabricar con esta tela y estas medidas: cambie la tela o las medidas para continuar.';
    function syncFlowLock(card) {
        var hasFabric = !!card.querySelector('select.sel-fabric');
        var telaLista = !hasFabric || (!!fieldValue(card, 'fabric_id') && !!fieldValue(card, 'color_id'));
        // Reunión 09-nov (fila 74): con verificación de fabricación las
        // restricciones no bloquean (planta las revisa): se sigue configurando.
        var noFabricable = telaLista && !!(card._corte && card._corte.bloquea) &&
            !conVerificacion(document.getElementById('safra-quoter-form'));
        var ready = telaLista && !noFabricable;
        card.querySelectorAll('.safra-field[data-flowlock]').forEach(function (wrap) {
            wrap.classList.toggle('flow-locked', !ready);
            wrap.querySelectorAll('input, select, textarea, button').forEach(function (el) {
                if (!ready) {
                    // La marca se estampa UNA sola vez: en pasadas siguientes el
                    // campo ya está disabled por este mismo candado y volver a
                    // estampar lo dejaría marcado como "disabled por otro".
                    if (el.dataset.flowDisabled === undefined) {
                        el.dataset.flowDisabled = el.disabled ? '' : '1';
                    }
                    el.disabled = true;
                } else if (el.dataset.flowDisabled !== undefined) {
                    if (el.dataset.flowDisabled === '1' && el.dataset.lockSameHeader !== '1') el.disabled = false;
                    delete el.dataset.flowDisabled;
                }
            });
        });
        var note = card.querySelector('.flow-lock-note');
        if (note) {
            note.classList.toggle('d-none', ready);
            note.innerHTML = '<i class="fa fa-lock"></i> ' + (noFabricable ? FLOW_LOCK_CORTE : FLOW_LOCK_TELA);
        }
    }

    // Pendientes 24-sep (7.2/8.1): en los sistemas de Panel Track la
    // apertura solo puede ser una de las combinaciones fabricables para el
    // ancho/traslape/telos digitados — las demás quedan deshabilitadas (se
    // ven, pero explican por qué no aplican). El servidor bloquea de todas
    // formas al guardar (E20014).
    var AP_COMBO = { derecha: 'unilateral_derecha', 1: 'unilateral_derecha',
                     izquierda: 'unilateral_izquierda', 2: 'unilateral_izquierda',
                     extremos: 'extremos', 3: 'extremos',
                     centro: 'centro', 4: 'centro',
                     libre: 'libre', 5: 'libre' };
    function restrictAperturaByCombos(card, idx) {
        if (!card.querySelector('[name="tamano_traslape_' + idx + '"]')) return;
        var sel = card.querySelector('[name="apertura_' + idx + '"]');
        if (!sel) return;
        var strip = card.querySelector('.opt-thumbs[data-for="apertura_' + idx + '"]');
        // Pendiente 2 (Safra, 5-oct): una apertura sin fórmula configurada
        // (hoy la Apertura Libre) no se muestra; las que sí tienen fórmula
        // se muestran y quedan en gris cuando no salen en las combinaciones.
        // Correo de Safra (19-oct): la Apertura Libre no sale en las
        // combinaciones pero el cliente la puede escoger siempre; el
        // servidor solo revisa el ancho de cada telo.
        var conFormula = (card._safraConfig || {}).aperturas_formula;
        var sinFormula = function (code) {
            return !!(code && code !== 'libre' && conFormula && conFormula.indexOf(code) === -1);
        };
        var fuera = function (code, allowed) {
            return !!(code && code !== 'libre' && allowed && allowed.indexOf(code) === -1);
        };
        var apply = function (allowed) {
            Array.prototype.forEach.call(sel.options, function (op) {
                var code = AP_COMBO[op.value];
                if (!code) return;
                op.hidden = sinFormula(code);
                op.disabled = op.hidden || fuera(code, allowed);
            });
            if (strip) strip.querySelectorAll('.opt-thumb').forEach(function (t) {
                var code = AP_COMBO[t.getAttribute('data-value')];
                t.hidden = sinFormula(code);
                var off = fuera(code, allowed);
                t.classList.toggle('opt-thumb-disabled', off);
                if (off) t.title = 'No se puede fabricar con estas medidas y telos';
            });
            var cur = AP_COMBO[sel.value];
            if (fuera(cur, allowed) || sinFormula(cur)) {
                sel.value = '';
                if (strip) strip.querySelectorAll('.opt-thumb.sel').forEach(function (t) { t.classList.remove('sel'); });
                sel.dispatchEvent(new Event('change', { bubbles: true }));
            }
        };
        var w = parseFloat((card.querySelector('[name="width_' + idx + '"]') || {}).value) || 0;
        var lamas = parseInt((card.querySelector('[name="quantity_lamas_' + idx + '"]') || {}).value, 10) || 0;
        if (!w || !lamas) { card._combos = []; apply(null); restrictRiel(card, idx); return; }
        var traslape = (card.querySelector('[name="tamano_traslape_' + idx + '"]') || {}).value || '';
        rpc('/cotizador/ajax/panel_lamas', { width: w, traslape: traslape, lamas: lamas, campos: camposLinea(card),
                                             system_id: (card.querySelector('.sel-system') || {}).value || null }).then(function (res) {
            var rows = (res && res.rows) || (Array.isArray(res) ? res : []);
            card._combos = rows;
            // Sprint 1.5 (fila 98): el Ancho del Telo se calcula con los
            // telos digitados (es el mismo para todas las aperturas), sin
            // esperar a que se pulse «Elegir».
            var anchoTelo = card.querySelector('[name="ancho_telo_' + idx + '"]');
            if (anchoTelo) anchoTelo.value = rows.length ? rows[0].ancho_telo_cm.toFixed(2) + ' cm' : '';
            apply(rows.length ? rows.map(function (r) { return r.codigo_apertura; }) : null);
            restrictRiel(card, idx);
        }).catch(function () { card._combos = []; apply(null); restrictRiel(card, idx); });
    }

    // Reunión 09-oct (fila 16): el «Tipo de Riel» queda limitado al riel de
    // la combinación (telos + apertura): «N Vías» o «Riel Velcrado». «Auto»
    // y los rieles sin canales en la etiqueta (Riel Suizo) no se tocan. Solo
    // aplica a los sistemas cuyo Tipo de Riel se expresa en vías; el
    // servidor hace el mismo cruce al guardar (E20029).
    function rielInfo(label) {
        var t = (label || '').toLowerCase();
        if (t.indexOf('velcrado') !== -1) return 'velcrado';
        var m = t.match(/(\d+)\s*v[ií]as/);
        return m ? parseInt(m[1], 10) : null;
    }
    // Sprint 1.5 (fila 99): un riel desde Referencias trae sus vías y la
    // marca Velcrado; las opciones de siempre se leen por la etiqueta.
    function rielInfoOpt(op) {
        if (op.getAttribute('data-velcrado') === '1') return 'velcrado';
        var c = parseInt(op.getAttribute('data-canales'), 10);
        return c ? c : rielInfo(op.text);
    }
    function rielNombre(riel) {
        return riel === 'velcrado' ? 'Riel Velcrado' : 'riel de ' + riel + ' vías';
    }
    // «Auto» usa el riel de la combinación de telos y apertura: el portal
    // lo muestra bajo el campo.
    function syncRielAuto(card, idx, riel) {
        var sel = card.querySelector('[name="riel_tipo_' + idx + '"]');
        if (!sel || sel.tagName !== 'SELECT') return;
        var ctl = sel.closest('.safra-control');
        var info = ctl && ctl.querySelector('.riel-auto-info');
        var op = sel.options[sel.selectedIndex];
        var esAuto = !!(op && op.value && rielInfoOpt(op) === null && /auto/i.test(op.text));
        if (!esAuto) { if (info) info.remove(); return; }
        if (!info && ctl) {
            info = document.createElement('div');
            info.className = 'riel-auto-info safra-help';
            ctl.appendChild(info);
        }
        if (info) info.textContent = riel ? 'Auto: se usará el ' + rielNombre(riel) + ' de la combinación.'
                                          : 'Auto: el riel se toma de la combinación (elija telos y apertura).';
    }
    function restrictRiel(card, idx, pick) {
        var sel = card.querySelector('[name="riel_tipo_' + idx + '"]');
        if (!sel || sel.tagName !== 'SELECT' || !card.querySelector('[name="tamano_traslape_' + idx + '"]')) return;
        var opts = Array.prototype.slice.call(sel.options).filter(function (o) { return o.value; });
        if (!opts.some(function (o) { return typeof rielInfoOpt(o) === 'number'; })) return;
        var ap = AP_COMBO[fieldValue(card, 'apertura')];
        var rielDe = function (r) { return r.codigo_condicion === 'riel_velcrado' ? 'velcrado' : r.canales; };
        // La combinación elegida en la tabla manda; sin elegir, si la
        // apertura tiene varias combinaciones con rieles distintos, se
        // permiten esos rieles (y si es uno solo, se elige).
        var filas = ap ? (card._combos || []).filter(function (r) { return r.codigo_apertura === ap; }) : [];
        var elegida = card._comboElegido;
        var fila = (elegida && elegida.codigo_apertura === ap && filas.some(function (r) {
            return r.total_telos === elegida.total_telos && rielDe(r) === rielDe(elegida);
        })) ? elegida : null;
        var riel = fila ? rielDe(fila) : null;
        var varios = null;
        if (!fila && filas.length) {
            var rs = [];
            filas.forEach(function (r) { if (rs.indexOf(rielDe(r)) === -1) rs.push(rielDe(r)); });
            if (rs.length === 1) riel = rs[0];
            else varios = rs;
        }
        // Mejoras Sprint 1.1 (21-oct, fila 16): la Apertura Libre no está en
        // la tabla, pero el riel sigue limitado a los de las combinaciones
        // posibles para esos telos (si hay un solo riel, se elige solo).
        var libres = null;
        if (ap === 'libre' && (card._combos || []).length) {
            libres = [];
            card._combos.forEach(function (r) { if (libres.indexOf(rielDe(r)) === -1) libres.push(rielDe(r)); });
            if (libres.length === 1) riel = libres[0];
        }
        if (!libres && varios) libres = varios;
        // El riel de la combinación sin opción en Tipo de Riel (p. ej. riel
        // de 7 vías): ni «Auto» puede usarlo; el campo queda por elegir.
        var falta = !!(riel && !opts.some(function (o) { return rielInfoOpt(o) === riel; }));
        var fuera = function (op) {
            var info = rielInfoOpt(op);
            if (falta) return true;
            if (libres && info !== null) return libres.indexOf(info) === -1;
            return !!(riel && info !== null && info !== riel);
        };
        opts.forEach(function (op) { op.disabled = fuera(op); });
        var ctlRiel = sel.closest('.safra-control');
        var avisoRiel = ctlRiel && ctlRiel.querySelector('.riel-falta-info');
        if (falta && ctlRiel) {
            if (!avisoRiel) {
                avisoRiel = document.createElement('div');
                avisoRiel.className = 'riel-falta-info safra-aviso-nodisp';
                ctlRiel.appendChild(avisoRiel);
            }
            avisoRiel.textContent = 'La combinación elegida usa el ' + rielNombre(riel) +
                ', que no está entre las opciones de Tipo de Riel: elija otra combinación.';
        } else if (avisoRiel) {
            avisoRiel.remove();
        }
        var strip = card.querySelector('.opt-thumbs[data-for="riel_tipo_' + idx + '"]');
        if (strip) strip.querySelectorAll('.opt-thumb').forEach(function (t) {
            var op = opts.filter(function (o) { return o.value === t.getAttribute('data-value'); })[0];
            var off = !!(op && op.disabled);
            t.classList.toggle('opt-thumb-disabled', off);
            t.title = off ? 'No corresponde al riel de la combinación' : '';
        });
        var cur = opts.filter(function (o) { return o.value === sel.value; })[0];
        var target = riel && opts.filter(function (o) { return rielInfoOpt(o) === riel; })[0];
        if ((cur && cur.disabled) || (pick && target) || (!sel.value && target)) {
            var nuevo = target ? target.value : '';
            if (nuevo !== sel.value) {
                sel.value = nuevo;
                if (strip) strip.querySelectorAll('.opt-thumb').forEach(function (t) {
                    t.classList.toggle('sel', t.getAttribute('data-value') === nuevo);
                });
                sel.dispatchEvent(new Event('change', { bubbles: true }));
            }
        }
        syncRielAuto(card, idx, riel);
    }

    // Sprint 1.5 (fila 118): opciones con fórmula (p. ej. los dobladillos
    // que caben en el rollo). El servidor evalúa las fórmulas con los datos
    // de la persiana; la respuesta se aplica en evalConditionals.
    function syncOpcionesFormula(card) {
        if (!card.querySelector('option[data-fml], .safra-field[data-fml]')) return;
        clearTimeout(card._fmlTimer);
        card._fmlTimer = setTimeout(function () {
            // 12-nov: si una respuesta llega después de la de una petición más
            // nueva (servidor lento), se descarta: no debe pisar la vigente.
            var seq = card._fmlSeq = (card._fmlSeq || 0) + 1;
            rpc('/cotizador/ajax/opciones_formula', {
                system_id: (card.querySelector('.sel-system') || {}).value || null,
                campos: camposLinea(card),
            }).then(function (res) {
                if (seq !== card._fmlSeq) return;
                card._optFormula = (res && res.opciones) || {};
                card._optAuto = (res && res.auto) || {};
                card._optAvisos = (res && res.avisos) || {};
                card._optMaximos = (res && res.maximos) || {};
                evalConditionals(card);
            }).catch(function () { /* sin respuesta: se ofrecen todas */ });
        }, 250);
    }

    // Sprint 1.5 (fila 104): con motor no hay cadena ni cordón extra — el
    // campo se oculta (y se limpia) si la persiana lleva motor.
    function syncExtraCadena(card) {
        var wrap = card.querySelector('.safra-field[data-field="extra_chain"]');
        if (!wrap) return;
        var motor = fieldValue(card, 'motor');
        var conMotor = fieldValue(card, 'has_motor') === '1' || !!(motor && motor !== '0' && motor !== 'sin');
        wrap.dataset.forceHide = conMotor ? '1' : '0';
    }

    // Pendientes 24-sep (12.1/12.2) y revisión 30-oct: el tipo de corte de
    // la tela y los mensajes de sus reglas en Validaciones (no fabricable,
    // añadido, corte atravesado) los calcula el servidor mientras se digita.
    // La aceptación del corte atravesado solo aparece si la tela se va a
    // atravesar (también con añadido); si la persiana no se puede fabricar
    // no aparece y el resto de la configuración queda bloqueada. Los avisos
    // van después del Coordinado (revisión 29-oct).
    function syncCorteAtravesado(card) {
        pedirCorte(card);
        var corte = card._corte || {};
        var wrap = card.querySelector('.safra-field[data-field="acepta_atravesado"]');
        // Reunión 30-oct (fila 143): en cortinas el check acepta el corte por paños.
        if (wrap) wrap.dataset.forceHide = ['atravesado', 'anadido', 'panos'].indexOf(corte.tipo) !== -1 ? '0' : '1';
        var avisos = corte.avisos || [];
        var note = card.querySelector('.corte-atravesado-note');
        if (!avisos.length) {
            if (note) note.remove();
            return;
        }
        // Reunión 3-nov: si el corte pide aceptación, el aviso va debajo del
        // check (así se ve a qué se refiere); si no, después de Coordinado.
        var conCheck = wrap && wrap.dataset.forceHide === '0';
        var ancla = (conCheck && wrap) || card.querySelector('.safra-field[data-field="coordinado"]') || wrap ||
            card.querySelector('.safra-field[data-field="color_id"]');
        if (!ancla) return;
        if (!note) {
            note = document.createElement('div');
            note.className = 'corte-atravesado-note safra-warn';
        }
        if (note.previousElementSibling !== ancla) ancla.insertAdjacentElement('afterend', note);
        note.innerHTML = '<span class="safra-warn-ico">⚠</span><span>' +
            avisos.map(function (a) { return esc(a.message); }).join('<br/>') + '</span>';
    }

    // Lo que se envía para el corte: la persiana completa, también lo que
    // el bloqueo de flujo dejó deshabilitado (FormData lo omite).
    function datosCorte(card) {
        var data = cardData(card);
        var suffix = new RegExp('_' + card.getAttribute('data-idx') + '$');
        card.querySelectorAll('[data-flow-disabled="1"][name]').forEach(function (el) {
            if ((el.type === 'checkbox' || el.type === 'radio') && !el.checked) return;
            if (suffix.test(el.name)) data[el.name.replace(suffix, '_0')] = el.value;
        });
        return data;
    }

    // Acta del 30-oct (Tubo, punto 8): los avisos de la ficha técnica salen
    // de sus reglas de Validaciones (mensaje y severidad del menú).
    function syncAvisosFicha(card) {
        var row = card.querySelector('.pi-avisosrow');
        var box = card.querySelector('.pi-avisos-ficha');
        if (!row || !box) return;
        var avisos = (card._corte || {}).avisos_ficha || [];
        row.classList.toggle('d-none', !avisos.length);
        box.innerHTML = avisos.length ? '<span class="safra-warn-ico">⚠</span><span>' +
            avisos.map(function (a) { return esc(a.message); }).join('<br/>') + '</span>' : '';
    }

    function pedirCorte(card) {
        var data = datosCorte(card);
        var clave = JSON.stringify(data);
        if (card._corteClave === clave) return;
        card._corteClave = clave;
        clearTimeout(card._corteTimer);
        card._corteTimer = setTimeout(function () {
            rpc('/cotizador/ajax/corte_tela', data).then(function (res) {
                if (card._corteClave !== clave) return;
                card._corte = res || {};
                evalConditionals(card);
                syncAvisosFicha(card);
            }).catch(function () {});
        }, 250);
    }

    // Ajustes Sprint 1.6 (26-oct, fila 160): la U_Observación del color
    // elegido se lee debajo del corte atravesable (o del color, si el
    // sistema no tiene ese campo).
    function syncObservacion(card) {
        var idx = card.getAttribute('data-idx');
        var sel = card.querySelector('[name="color_id_' + idx + '"]');
        var op = sel && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
        var texto = (op && sel.value && op.getAttribute('data-obs')) || '';
        var note = card.querySelector('.safra-observacion-note');
        if (!texto) {
            if (note) note.remove();
            return;
        }
        var ancla = card.querySelector('.safra-field[data-field="acepta_atravesado"]') ||
            card.querySelector('.safra-field[data-field="atravesar_tela"]') ||
            (sel && sel.closest('.safra-field'));
        if (!ancla) return;
        // Reunión 3-nov: el aviso del corte puede ir debajo del mismo check;
        // la observación va después de él.
        var corteNote = card.querySelector('.corte-atravesado-note');
        if (corteNote && corteNote.previousElementSibling === ancla) ancla = corteNote;
        if (!note) {
            note = document.createElement('div');
            note.className = 'safra-observacion-note safra-warn';
        }
        if (note.previousElementSibling !== ancla) ancla.insertAdjacentElement('afterend', note);
        note.innerHTML = '<span class="safra-warn-ico">ℹ</span><span>' + esc(texto) + '</span>';
    }

    // 29-sep (8.3): visor de imagen — toda opción con imagen se puede
    // ampliar (clic abre, clic cierra).
    function openLightbox(src) {
        if (!src) return;
        var ov = document.createElement('div');
        ov.className = 'safra-lightbox';
        ov.innerHTML = '<img src="' + src + '" alt=""/>';
        ov.addEventListener('click', function () { ov.remove(); });
        document.body.appendChild(ov);
    }

    // 29-sep (8.3): desplegable con miniaturas por ítem. El menú se arma
    // desde las opciones del select oculto cada vez que se abre, así
    // refleja cualquier filtro (kits, densidad, combinaciones…).
    function sidSync(drop) {
        var sel = document.querySelector('[name="' + drop.getAttribute('data-for') + '"]');
        if (!sel) return;
        var op = sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
        var img = op && sel.value ? op.getAttribute('data-img') : null;
        var thumb = drop.querySelector('.sid-thumb');
        var label = drop.querySelector('.sid-label');
        thumb.innerHTML = img ? '<img src="' + esc(img) + '" alt="" title="Clic para ampliar"/>' : '';
        label.textContent = (op && sel.value) ? op.text : ((sel.options[0] || {}).text || '-- Seleccione uno --');
        drop.classList.toggle('sid-empty', !sel.value);
    }
    function sidBuildMenu(drop) {
        var sel = document.querySelector('[name="' + drop.getAttribute('data-for') + '"]');
        var menu = drop.querySelector('.sid-menu');
        if (!sel || !menu) return;
        if (drop.classList.contains('sid-tabla')) {
            menu.innerHTML = sidTablaHtml(drop, sel);
            return;
        }
        menu.innerHTML = Array.prototype.map.call(sel.options, function (op) {
            if (op.hidden) return '';
            var img = op.getAttribute('data-img');
            return '<div class="sid-item' + (op.disabled ? ' sid-off' : '') +
                (op.value === sel.value ? ' sid-sel' : '') +
                '" data-value="' + esc(op.value) + '">' +
                '<span class="sid-thumb">' + (img ? '<img loading="lazy" src="' + esc(img) + '" alt=""/>' : '') + '</span>' +
                '<span>' + esc(op.text) + '</span></div>';
        }).join('');
    }
    // Revisión 30-oct (Dobladillo o Bajo falso): columnas Alto máximo
    // (ancho del rollo + riel − dobladillo superior − consumo, calculado en el
    // servidor), la opción y si aplica con el alto pedido (su fórmula).
    function sidTablaHtml(drop, sel) {
        var card = drop.closest('.safra-line');
        var idx = card ? card.getAttribute('data-idx') : '';
        var code = sel.name.replace(/_\d+$/, '');
        var maximos = ((card && card._optMaximos) || {})[code] || {};
        var alto = parseFloat(((card && card.querySelector('[name="height_' + idx + '"]')) || {}).value) || 0;
        var m = function (v) { return v.toFixed(3).replace('.', ',') + ' m'; };
        var html = '<div class="sid-head"><span>Alto máximo</span><span>Opción</span>' +
            '<span>¿Aplica' + (alto ? ' con ' + m(alto) : '') + '?</span></div>';
        Array.prototype.forEach.call(sel.options, function (op) {
            if (op.hidden && !op.hasAttribute('data-fml-off')) return;
            if (!op.value) {
                html += '<div class="sid-item' + (sel.value ? '' : ' sid-sel') + '" data-value="">' +
                    '<span></span><span>' + esc(op.text) + '</span><span></span></div>';
                return;
            }
            var max = maximos[op.value];
            var aplica = !op.disabled;
            html += '<div class="sid-item' + (aplica ? '' : ' sid-off') +
                (op.value === sel.value ? ' sid-sel' : '') + '" data-value="' + esc(op.value) + '">' +
                '<span class="sid-max">' + (max ? m(max) : '—') + '</span>' +
                '<span>' + esc(op.text) + '</span>' +
                '<span class="sid-aplica ' + (aplica ? 'si' : 'no') + '">' + (aplica ? 'Sí' : 'No') + '</span></div>';
        });
        return html;
    }
    document.addEventListener('click', function (e) {
        var openMenus = document.querySelectorAll('.sel-imgdrop .sid-menu:not(.d-none)');
        var drop = e.target.closest && e.target.closest('.sel-imgdrop');
        openMenus.forEach(function (m) { if (!drop || !drop.contains(m)) m.classList.add('d-none'); });
        if (!drop) return;
        var sel = document.querySelector('[name="' + drop.getAttribute('data-for') + '"]');
        if (!sel || sel.disabled) return;
        // Zoom: clic sobre la miniatura del elegido (no abre el menú).
        var thumbImg = e.target.closest('.sid-toggle .sid-thumb img');
        if (thumbImg) { openLightbox(thumbImg.src); return; }
        var item = e.target.closest('.sid-item');
        if (item) {
            if (item.classList.contains('sid-off')) return;
            sel.value = item.getAttribute('data-value');
            sel.dispatchEvent(new Event('change', { bubbles: true }));
            drop.querySelector('.sid-menu').classList.add('d-none');
            sidSync(drop);
            return;
        }
        if (e.target.closest('.sid-toggle')) {
            var menu = drop.querySelector('.sid-menu');
            if (menu.classList.contains('d-none')) { sidBuildMenu(drop); menu.classList.remove('d-none'); }
            else menu.classList.add('d-none');
        }
    });
    // El valor puede cambiar por fuera (applyValues, filtros): reflejarlo.
    document.addEventListener('change', function (e) {
        var modo = e.target.getAttribute && e.target.getAttribute('data-display');
        if (modo === 'list_thumbs' || modo === 'tabla') {
            var drop = document.querySelector('.sel-imgdrop[data-for="' + e.target.name + '"]');
            if (drop) sidSync(drop);
        }
    });

    // Bloque 3 (acuerdos 17-sep y 28-sep): con «Mismo cabezal» activo el
    // Tipo de Plano y el Segmento son de la secuencia y se diligencian en
    // el configurador — la card los oculta pero conserva sus valores (el
    // modal los escribe ahí). Sin Mismo cabezal, una persiana individual
    // también puede ir en un plano: los dos campos aparecen en su línea.
    function syncPlanoFields(card) {
        var idx = card.getAttribute('data-idx');
        var sh = card.querySelector('[name="same_header_' + idx + '"]');
        if (!sh) return;
        ['tipo_plano', 'num_segmento'].forEach(function (code) {
            var wrap = card.querySelector('.safra-field[data-field="' + code + '"]');
            if (wrap) {
                wrap.dataset.forceHide = sh.checked ? '1' : '0';
                wrap.dataset.keepValue = sh.checked ? '1' : '0';
            }
        });
    }

    // Opciones del Segmento en el catálogo que no son números (p. ej.
    // Izquierda y Derecha «Solo con» el plano CASA): la lista 1..N se rehace
    // con cada plano y no debe perderlas. Se guardan las que trajo el
    // servidor (con su dependencia) y se vuelven a poner.
    function segmentoExtras(ns) {
        if (!ns._segExtras) {
            ns._segExtras = Array.prototype.filter.call(ns.options, function (o) {
                return o.value && !/^\d+$/.test(o.value);
            }).map(function (o) { return o.cloneNode(true); });
        }
        return ns._segExtras;
    }

    // Las mismas opciones, ya filtradas por su dependencia con el plano
    // dado (para el configurador de secuencias, que no usa la card).
    function segmentoExtrasPara(card, plano) {
        var idx = card && card.getAttribute('data-idx');
        var ns = idx && card.querySelector('[name="num_segmento_' + idx + '"]');
        if (!ns || ns.tagName !== 'SELECT') return [];
        return segmentoExtras(ns).filter(function (o) {
            var dep = o.getAttribute('data-dep-field');
            if (!dep) return true;
            var actual = dep === 'tipo_plano' ? plano : fieldValue(card, dep);
            return dependsMatch(actual, o.getAttribute('data-dep-value'), '', '');
        }).map(function (o) { return { value: o.value, label: o.text }; });
    }

    // Reunión 28-sep (fila 112): en una persiana individual el Segmento
    // ofrece 1..N según el plano elegido (data-seg), sin los segmentos que
    // ya usa otra secuencia o persiana del pedido con el mismo plano.
    function syncSegmentoLinea(card) {
        var idx = card.getAttribute('data-idx');
        var sh = card.querySelector('[name="same_header_' + idx + '"]');
        var tp = card.querySelector('[name="tipo_plano_' + idx + '"]');
        var ns = card.querySelector('[name="num_segmento_' + idx + '"]');
        if (!tp || !ns || ns.tagName !== 'SELECT' || (sh && sh.checked)) return;
        var op = tp.options[tp.selectedIndex];
        var total = tp.value ? parseInt((op && op.getAttribute('data-seg')) || '0', 10) : 0;
        var plano = (tp.value || '').toUpperCase();
        var tomados = {};
        document.querySelectorAll('#lines-container .safra-line').forEach(function (otra) {
            if (otra === card || !plano) return;
            var oi = otra.getAttribute('data-idx');
            var otp = otra.querySelector('[name="tipo_plano_' + oi + '"]');
            var ons = otra.querySelector('[name="num_segmento_' + oi + '"]');
            if (otp && ons && ons.value && (otp.value || '').toUpperCase() === plano) tomados[ons.value] = true;
        });
        var extras = segmentoExtras(ns);
        var cur = ns.value;
        var vacio = (ns.options[0] && !ns.options[0].value) ? ns.options[0].text : '-- Seleccione uno --';
        var html = '<option value="">' + esc(vacio) + '</option>';
        for (var i = 1; i <= total; i++) {
            if (tomados[i] && String(i) !== cur) continue;
            html += '<option value="' + i + '"' + (String(i) === cur ? ' selected' : '') + '>' + i + '</option>';
        }
        // Las que no aplican con este plano las oculta evalConditionals
        // por su dependencia (data-dep-field), como en cualquier lista.
        extras.forEach(function (o) {
            if (tomados[o.value] && o.value !== cur) return;
            var c = o.cloneNode(true);
            c.hidden = false;
            c.disabled = false;
            c.toggleAttribute('selected', o.value === cur);
            html += c.outerHTML;
        });
        ns.innerHTML = html;
        if (cur && ns.value !== cur) ns.value = '';
    }
    function syncSegmentosPedido() {
        document.querySelectorAll('#lines-container .safra-line').forEach(syncSegmentoLinea);
    }
    // Un cambio de plano, segmento o Mismo cabezal en cualquier persiana
    // cambia lo disponible en las demás.
    document.addEventListener('change', function (e) {
        var n = (e.target && e.target.name) || '';
        if (/^(tipo_plano|num_segmento)_\d+$/.test(n)) syncSegmentosPedido();
    });
    document.addEventListener('safra:toggle', function (e) {
        if (/^same_header_\d+$/.test((e.detail && e.detail.name) || '')) syncSegmentosPedido();
    });

    function evalConditionals(card) {
        syncColorUnique(card);
        syncFlowLock(card);
        syncCorteAtravesado(card);
        syncObservacion(card);
        syncPlanoFields(card);
        syncSegmentoLinea(card);
        syncExtraCadena(card);
        var fabFlags = (fabricsById[fieldValue(card, 'fabric_id')]) || {};
        // Safra (15-dic): un color «No estampable» apaga la marca Estampable
        // de su referencia (oculta y limpia «Diseño de impresión»).
        var selColorFlag = card.querySelector('[name="color_id_' + card.getAttribute('data-idx') + '"]');
        var opColor = selColorFlag && selColorFlag.selectedIndex >= 0 ? selColorFlag.options[selColorFlag.selectedIndex] : null;
        if (fabFlags.printable && opColor && selColorFlag.value && opColor.getAttribute('data-no-estampable') === '1') {
            fabFlags = Object.assign({}, fabFlags, { printable: false });
        }
        // Safra (21-dic): igual, un color «No texturizable» apaga la marca
        // Texturizable (oculta y limpia «Diseño de Textura»).
        if (fabFlags.texturable && opColor && selColorFlag.value && opColor.getAttribute('data-no-texturizable') === '1') {
            fabFlags = Object.assign({}, fabFlags, { texturable: false });
        }
        var cleared = false;
        card.querySelectorAll('.safra-field').forEach(function (wrap) {
            var show = true;
            var depField = wrap.getAttribute('data-depends-field');
            if (depField) show = dependsMatch(fieldValue(card, depField), wrap.getAttribute('data-depends-value'),
                                              fieldRef(card, depField), fieldEti(card, depField));
            var flag = wrap.getAttribute('data-flag');
            if (show && flag) show = !!fabFlags[flag];
            // Ocultamiento forzado por lógica propia (corte atravesado).
            if (wrap.dataset.forceHide === '1') show = false;
            // Revisión 17-sep: al ocultarse un campo, su valor se limpia
            // para que no viajen datos huérfanos de una configuración previa
            // (p. ej. cambiar de tela estampable a una que no lo es).
            // keepValue preserva el valor de los campos ocultos por lógica
            // propia (el plano de una secuencia).
            if (!show && wrap.dataset.vis === '1' && wrap.dataset.keepValue !== '1') {
                wrap.querySelectorAll('input, select, textarea').forEach(function (el) {
                    if (el.type === 'checkbox') {
                        if (el.checked) {
                            el.checked = false; cleared = true;
                            var tg = el.closest('.safra-toggle');
                            if (tg) {
                                tg.classList.remove('on');
                                var txt = tg.querySelector('.safra-toggle-text');
                                if (txt) txt.textContent = 'No';
                            }
                        }
                    } else if (el.value) {
                        el.value = ''; cleared = true;
                    }
                });
            }
            wrap.dataset.vis = show ? '1' : '0';
            wrap.classList.toggle('d-none', !show);
            // 4-nov (COT-SAF-00111): un campo oculto no es obligatorio; si
            // lo fuera, el navegador no deja enviar «Finalizar pedido» y no
            // dice por qué (no puede mostrarlo). Al reaparecer, vuelve a serlo.
            wrap.querySelectorAll('[required], [data-req-oculto]').forEach(function (el) {
                if (!show && el.required) {
                    el.required = false;
                    el.dataset.reqOculto = '1';
                } else if (show && el.dataset.reqOculto) {
                    el.required = true;
                    delete el.dataset.reqOculto;
                }
            });
        });
        // Las limpiezas pueden destapar otras dependencias en cadena.
        if (cleared && !card._safraReeval) {
            card._safraReeval = true;
            try { evalConditionals(card); } finally { card._safraReeval = false; }
            return;
        }
        // Fase 5.4a: dependencias inteligentes entre campos.
        smartDependencies(card);
        // Fase 5.1 (Sheer Deluxe): los insumos con densidad máxima se
        // ocultan cuando la densidad de la tela elegida la supera.
        var densidad = (fabricsById[fieldValue(card, 'fabric_id')] || {}).densidad || 0;
        card.querySelectorAll('option[data-dmax]').forEach(function (op) {
            var dmax = parseFloat(op.getAttribute('data-dmax')) || 0;
            var blocked = densidad > 0 && dmax > 0 && densidad > dmax;
            op.hidden = blocked;
            op.disabled = blocked;
            if (blocked && op.selected) op.parentNode.value = '';
        });
        // Sprint 1.5 (filas 97 y 112): opciones que dependen de otro campo
        // (Posición Telo Fijo según la apertura, curva «Más de 50 cm» solo
        // en Plano U). Si la elegida deja de aplicar, se borra.
        // Fila 118: las opciones con fórmula se ofrecen según la respuesta
        // del servidor (card._optFormula); mientras no llega, se muestran.
        var optCleared = false, perdidas = [];
        var porFormula = card._optFormula || {};
        // Reunión 15-oct: opciones solo con ciertas telas (fila 50, p. ej.
        // perfiles) o solo con ciertos tubos (fila 68, p. ej. el cabezal
        // cuadrado con R8 y R16); el tubo es el que calculó la ficha técnica.
        var telasLinea = [fieldValue(card, 'fabric_id'), fieldValue(card, 'fabric_id_2')].filter(Boolean);
        var tuboLinea = ((card._tubo && card._tubo.efectivo) || '').trim().toLowerCase();
        card.querySelectorAll('option[data-dep-field], option[data-dep2-field], option[data-conds], option[data-fml], option[data-telas], option[data-sin-telas], option[data-tubos]').forEach(function (op) {
            var ok = opcionDependeOk(card, op);
            var code = (op.parentNode.name || '').replace(/_\d+$/, '');
            var okFml = true;
            if (ok && op.getAttribute('data-fml') === '1' && porFormula[code]) {
                ok = okFml = porFormula[code].indexOf(op.value) !== -1;
            }
            // Revisión 30-oct: la lista de dobladillos muestra en «No» las que
            // la fórmula no ofrece (las demás ocultas no salen).
            op.toggleAttribute('data-fml-off', !okFml);
            var telasOp = op.getAttribute('data-telas');
            if (ok && telasOp && telasLinea.length) {
                ok = telasOp.split(',').some(function (t) { return telasLinea.indexOf(t) !== -1; });
            }
            // Reunión 28-oct (fila 50): el perfil sirve con todas las telas
            // menos sus no compatibles (p. ej. telas gruesas en un perfil redondo).
            var sinTelasOp = op.getAttribute('data-sin-telas');
            if (ok && sinTelasOp && telasLinea.length) {
                ok = !sinTelasOp.split(',').some(function (t) { return telasLinea.indexOf(t) !== -1; });
            }
            var tubosOp = op.getAttribute('data-tubos');
            if (ok && tubosOp && tuboLinea) {
                ok = tubosOp.split('|').some(function (t) { return t.trim().toLowerCase() === tuboLinea; });
            }
            op.hidden = !ok;
            op.disabled = !ok;
            var sel = op.parentNode;
            var strip = sel && card.querySelector('.opt-thumbs[data-for="' + sel.name + '"]');
            if (strip) strip.querySelectorAll('.opt-thumb').forEach(function (th) {
                if (th.getAttribute('data-value') === op.value) th.classList.toggle('d-none', !ok);
            });
            if (!ok && op.selected && sel.value) {
                perdidas.push([sel, nombreOpcion(op)]);
                sel.value = ''; optCleared = true;
            }
        });
        // Hallazgo R-034: si otra opción con el mismo nombre sí aplica (p. ej.
        // la felpa «Si» que va con el Perfil elegido), queda elegida esa.
        perdidas.forEach(function (p) {
            var gemela = Array.prototype.find.call(p[0].options, function (o) {
                return o.value && !o.hidden && !o.disabled && !o.hasAttribute('data-sin-stock') &&
                    nombreOpcion(o) === p[1];
            });
            if (gemela) p[0].value = gemela.value;
        });
        if (optCleared && !card._safraReeval) {
            card._safraReeval = true;
            try { evalConditionals(card); } finally { card._safraReeval = false; }
            valorCambioSolo(card);
            return;
        }
        if (aplicarAutoYAvisos(card) && !card._safraReeval) {
            card._safraReeval = true;
            try { evalConditionals(card); } finally { card._safraReeval = false; }
            valorCambioSolo(card);
            return;
        }
        // Un título de sección se oculta si todos sus campos quedaron ocultos
        // (ej: DISEÑO DE IMPRESIÓN con una tela no estampable). 24-nov
        // (hallazgo R-002): FICHA TÉCNICA siempre se ve, aunque el sistema no
        // tenga campos en ella: lleva el Producto y la ficha.
        card.querySelectorAll('.safra-section-title:not(.safra-section-ficha)').forEach(function (title) {
            var el = title.nextElementSibling, any = false;
            while (el && !el.classList.contains('safra-section-title')) {
                if (el.classList.contains('safra-field') &&
                    !el.classList.contains('d-none') && !el.classList.contains('tela-hidden')) {
                    any = true; break;
                }
                el = el.nextElementSibling;
            }
            title.classList.toggle('d-none', !any);
        });
        syncSumaSegmentos(card);
        syncSinStock(card);
    }

    // Acta del 30-oct (Tubo, punto 8): las opciones sin existencias se ven en
    // gris con «(sin stock)», como las telas, y no se pueden elegir aunque
    // otra regla del formulario las vuelva a habilitar.
    var SIN_STOCK = ' (sin stock)';
    function nombreOpcion(op) {
        return op.textContent.replace(SIN_STOCK, '').trim().toLowerCase();
    }
    function syncSinStock(card) {
        card.querySelectorAll('option[data-sin-stock]').forEach(function (op) {
            op.disabled = true;
            var sel = op.parentNode;
            var strip = sel && card.querySelector('.opt-thumbs[data-for="' + sel.name + '"]');
            if (strip) strip.querySelectorAll('.opt-thumb').forEach(function (th) {
                if (th.getAttribute('data-value') === op.value) th.classList.add('opt-thumb-disabled');
            });
        });
    }

    // Reunión 22-oct (fila 101): mientras se digitan los segmentos del Riel
    // curvo, debajo del último se muestra cuánto suman frente al ancho (la
    // misma cuenta de E20036 al guardar).
    var SEGMENTOS_PLANO = {
        LID: ['segmento_1', 'segmento_2'],
        U: ['segmento_1_u', 'segmento_2', 'segmento_3'],
    };
    function syncSumaSegmentos(card) {
        var idx = card.getAttribute('data-idx');
        var old = card.querySelector('.seg-suma');
        if (old) old.remove();
        var plano = fieldValue(card, 'tipoplano_cortina');
        var codes = SEGMENTOS_PLANO[plano];
        if (!codes) return;
        var num = function (code) {
            return parseFloat(String(fieldValue(card, code) || '0').replace(',', '.')) || 0;
        };
        var medida = function (code) {
            return fieldValue(card, code) === 'mas' ? num(code + '_m') : num(code);
        };
        var ancho = parseFloat((card.querySelector('[name="width_' + idx + '"]') || {}).value) || 0;
        var partes = codes.map(medida);
        var suma = partes.reduce(function (a, b) { return a + b; }, 0);
        var ultimo = null;
        codes.concat(codes.map(function (c) { return c + '_m'; })).forEach(function (c) {
            var w = card.querySelector('.safra-field[data-field="' + c + '"]');
            if (w && !w.classList.contains('d-none') &&
                    (!ultimo || (ultimo.compareDocumentPosition(w) & Node.DOCUMENT_POSITION_FOLLOWING))) ultimo = w;
        });
        if (!ultimo || !ancho || !suma) return;
        var m = function (v) { return v.toFixed(2).replace('.', ',') + ' m'; };
        var dif = Math.round((ancho - suma) * 1000) / 1000;
        var box = document.createElement('div');
        if (Math.abs(dif) <= 0.005) {
            box.className = 'seg-suma ok';
            box.textContent = 'Los segmentos suman el ancho: ' + m(suma) + '.';
        } else {
            box.className = 'seg-suma ' + (dif < 0 || partes.every(Boolean) ? 'mal' : '');
            box.textContent = 'El ancho es ' + m(ancho) + ' y los segmentos suman ' + m(suma) +
                (dif > 0 ? ': faltan ' + m(dif) + '.' : ': sobran ' + m(-dif) + '.');
        }
        (ultimo.querySelector('.safra-control') || ultimo).appendChild(box);
    }

    // 12-nov: cuando un campo cambia sin que el cliente lo toque (la opción
    // que se elige sola o la que deja de aplicar), el precio y las fórmulas
    // de las demás opciones se recalculan como si lo hubiera elegido él (el
    // bajo falso que se elegía solo no entraba al precio).
    // El desplegable propio (lista con foto, tabla de dobladillos) y las
    // miniaturas muestran el valor del select oculto, que cambió sin evento:
    // se reflejan para que no sigan diciendo «Seleccione uno».
    function sincronizarImagenes(card) {
        card.querySelectorAll('.sel-imgdrop').forEach(function (drop) { sidSync(drop); });
        card.querySelectorAll('.opt-thumbs[data-for]').forEach(function (strip) {
            var sel = card.querySelector('[name="' + strip.getAttribute('data-for') + '"]');
            if (!sel) return;
            strip.querySelectorAll('.opt-thumb').forEach(function (t) {
                t.classList.toggle('sel', !!sel.value && t.getAttribute('data-value') === sel.value);
            });
        });
    }

    function valorCambioSolo(card) {
        sincronizarImagenes(card);
        fetchPriceSoon(card);
        syncOpcionesFormula(card);
    }

    // Ajustes 20 y 22-oct: la opción que «se elige sola» por su fórmula
    // (riel o cenefa dividida si el ancho supera el máximo, cenefa añadida
    // si supera el rollo) queda elegida y las demás bloqueadas; los avisos
    // se muestran bajo el campo. Fila 87: si por las dependencias queda una
    // sola opción, se elige. Devuelve true si cambió algún valor.
    function aplicarAutoYAvisos(card) {
        var idx = card.getAttribute('data-idx');
        var auto = card._optAuto || {}, avisos = card._optAvisos || {};
        var cambio = false;
        card.querySelectorAll('.safra-field[data-fml]').forEach(function (wrap) {
            var code = wrap.getAttribute('data-field');
            var sel = wrap.querySelector('select[name="' + code + '_' + idx + '"]');
            var visible = !wrap.classList.contains('d-none');
            var elegida = visible && auto[code];
            if (sel) {
                Array.prototype.forEach.call(sel.options, function (op) {
                    if (op.dataset.autoLock === '1') { op.disabled = false; delete op.dataset.autoLock; }
                    if (elegida && op.value && op.value !== elegida && !op.disabled) {
                        op.disabled = true;
                        op.dataset.autoLock = '1';
                    }
                });
                if (elegida && sel.value !== elegida &&
                        Array.prototype.some.call(sel.options, function (o) { return o.value === elegida; })) {
                    sel.value = elegida;
                    cambio = true;
                }
            }
            var box = wrap.querySelector('.fml-aviso');
            if (box) {
                var textos = visible ? (avisos[code] || []) : [];
                box.innerHTML = textos.map(function (t) { return '<div>' + esc(t) + '</div>'; }).join('');
                box.classList.toggle('d-none', !textos.length);
            }
        });
        card.querySelectorAll('select').forEach(function (sel) {
            if (sel.value || !sel.querySelector('option[data-dep-field], option[data-dep2-field], option[data-conds]')) return;
            var wrap = sel.closest('.safra-field');
            if (!wrap || wrap.classList.contains('d-none')) return;
            var libres = Array.prototype.filter.call(sel.options, function (o) {
                return o.value && !o.disabled && !o.hidden;
            });
            // Revisión 30-oct: solo si la que queda depende de otro campo; una
            // opción sin dependencia (Plano U del Riel curvo) no se elige sola
            // porque las demás estén ocultas.
            if (libres.length === 1 && (libres[0].hasAttribute('data-dep-field') || libres[0].hasAttribute('data-dep2-field') ||
                                        libres[0].hasAttribute('data-conds'))) {
                sel.value = libres[0].value; cambio = true;
            }
        });
        return cambio;
    }

    function loadColorsFor(card, selFabric) {
        var idx = card.getAttribute('data-idx');
        var target = selFabric.getAttribute('data-color-target');
        var selColor = card.querySelector('[name="' + target + '_' + idx + '"]');
        if (!selColor) return Promise.resolve();
        var fid = selFabric.value;
        if (!fid) {
            selColor.innerHTML = '<option value="">-- Seleccione referencia --</option>';
            selColor.disabled = true; return Promise.resolve();
        }
        selColor.innerHTML = '<option value="">Cargando...</option>';
        selColor.disabled = true;
        var sysId = (card.querySelector('.sel-system') || {}).value || null;
        return rpc('/cotizador/ajax/colores', { fabric_id: fid, system_id: sysId }).then(function (colors) {
            var html = '<option value="">-- Seleccione color --</option>';
            (colors || []).forEach(function (c) {
                var off = c.available === false;
                html += '<option value="' + esc(c.id) + '" data-code="' + esc(c.code || '') + '"' +
                    (c.ids && c.ids.length > 1 ? ' data-ids="' + esc(c.ids.join(',')) + '"' : '') +
                    (c.obs ? ' data-obs="' + esc(c.obs) + '"' : '') +
                    (c.no_estampable ? ' data-no-estampable="1"' : '') +
                    (c.no_texturizable ? ' data-no-texturizable="1"' : '') +
                    (off ? ' disabled' : '') + '>' + esc(c.name) + (off ? ' (sin stock)' : '') + '</option>';
            });
            selColor.innerHTML = html; selColor.disabled = false;
        }).catch(function () { selColor.innerHTML = '<option value="">Error</option>'; });
    }

    // 24-nov (hallazgos R-003/R-005/R-011/R-012/R-020): el sistema no tiene
    // el campo Referencia (rieles armados, motores ensamblados): la persiana
    // no lleva tela.
    function sinTela(card) {
        var cfg = card._safraConfig || {};
        if (cfg.sin_tela !== undefined) return !!cfg.sin_tela;
        var idx = card.getAttribute('data-idx');
        return !!(card.querySelector('.sel-system') || {}).value &&
            !card.querySelector('[name="fabric_id_' + idx + '"]');
    }

    // Producto: nombre calculado (sistema + referencias + colores) y los
    // límites de la ficha técnica configurados (producto terminado).
    function updateProductName(card) {
        var idx = card.getAttribute('data-idx');
        var f = card.querySelector('[name="fabric_id_' + idx + '"]');
        var c = card.querySelector('[name="color_id_' + idx + '"]');
        var pi = card.querySelector('.pi-producto');
        if (!pi || (!sinTela(card) && (!f || !c))) return;
        var sysSel = card.querySelector('.sel-system');
        var sysTxt = sysSel ? (sysSel.options[sysSel.selectedIndex] || {}).text : '';
        var refTxt = f ? ((f.options[f.selectedIndex] || {}).text || '') : '';
        var colTxt = c ? ((c.options[c.selectedIndex] || {}).text || '') : '';
        // Revisión 17-sep: el producto refleja la combinación completa de
        // telas («… Blackout Melisa Blanco + Ébano Beige»).
        var combos = '';
        for (var n = 2; n <= 5; n++) {
            var fN = card.querySelector('[name="fabric_id_' + n + '_' + idx + '"]');
            var cN = card.querySelector('[name="color_id_' + n + '_' + idx + '"]');
            if (fN && fN.value) {
                var refN = (fN.options[fN.selectedIndex] || {}).text || '';
                var colN = (cN && cN.value) ? ((cN.options[cN.selectedIndex] || {}).text || '') : '';
                combos += ' + ' + (refN + ' ' + colN).trim();
            }
        }
        // Sin tela (riel armado, motor ensamblado) el producto es el sistema.
        pi.textContent = sinTela(card) ? (sysTxt || '').trim()
            : ('Persiana ' + (sysTxt || '') + ' ' + refTxt + ' ' + colTxt + combos).replace(/\s+/g, ' ').trim();
        var ficha = fichaLimits(card);
        var q = function (sel) { return card.querySelector(sel); };
        if (q('.pi-wmin')) {
            q('.pi-wmin').textContent = (ficha.wmin || 0) + ' mts';
            q('.pi-wmax').textContent = (ficha.wmax || 0) + ' mts';
            q('.pi-hmin').textContent = (ficha.hmin || 0) + ' mts';
            q('.pi-hmax').textContent = (ficha.hmax || 0) + ' mts';
        }
        var row = q('.pi-ficharow');
        if (row) row.classList.remove('d-none');
    }

    // Límites configurados de la ficha (con Exhibición, los de exhibición).
    function fichaLimits(card) {
        var idx = card.getAttribute('data-idx');
        var cfg = card._safraConfig || {};
        var ficha = cfg.ficha || {};
        // Reunión 28-sep (fila 3): marcada como Exhibición, la ficha
        // muestra los mínimos y máximos de exhibición del sistema.
        var exh = card.querySelector('[name="exhibition_' + idx + '"]');
        if (exh && exh.checked && cfg.ficha_exh) ficha = Object.assign({}, ficha, cfg.ficha_exh);
        return ficha;
    }

    // Sprint 2 de precios: varios cambios seguidos piden el precio una vez.
    // 13-nov (Safra): como el portal actual de Safra, cada campo que cobra
    // muestra a la derecha lo que suma a la persiana (sin Safra Express, que
    // va sobre el total); se actualiza con cada cambio.
    function pintarPrecioCampos(card, porCampo, camposPrecio, listas, pcts, notas) {
        // 19-nov (Safra): el valor de cada campo con su descuento; en la
        // Referencia, encima, la tela a precio de lista tachada.
        listas = listas || {};
        pcts = pcts || {};
        notas = notas || {};
        card.querySelectorAll('.safra-price[data-price-for]').forEach(function (el) {
            var code = el.getAttribute('data-price-for');
            var cobra = Object.prototype.hasOwnProperty.call(porCampo, code);
            var txt = cobra ? money(porCampo[code])
                : (camposPrecio.indexOf(code) !== -1 ? money(0) : '');
            el.innerHTML = (cobra && listas[code]
                ? '<span class="price-strike pi-campo-lista">' + esc(money(listas[code])) + '</span>' : '') + esc(txt) +
                // El % de descuento, si la variable lo muestra.
                (cobra && pcts[code] ? '<span class="pi-campo-pct">−' + esc(String(pcts[code]).replace('.', ',')) + ' %</span>' : '') +
                // Hallazgo R-085: por qué baja (p. ej. el motor de la
                // segunda persiana alineada).
                (cobra && notas[code] ? '<span class="pi-campo-nota">' + esc(notas[code]) + '</span>' : '');
        });
    }

    // 20-nov (Safra): al editar una cotización guardada, los precios que
    // no estaban o cambiaron desde que se guardó van en azul, con lo que
    // costaban entonces.
    function textoAntes(valor) {
        return valor ? 'Cuando se guardó la cotización: ' + money(Math.round(valor))
            : 'No se cobraba cuando se guardó la cotización';
    }

    function marcarCambios(card, antes) {
        card.querySelectorAll('.safra-price[data-price-for]').forEach(function (el) {
            var code = el.getAttribute('data-price-for');
            var cambio = Object.prototype.hasOwnProperty.call(antes, code) && !!el.textContent;
            el.classList.toggle('pi-cambio', cambio);
            el.title = cambio ? textoAntes(antes[code]) : '';
        });
    }

    function lineasPrevias(card) {
        var res = [];
        var cards = document.querySelectorAll('#lines-container .safra-line');
        for (var i = 0; i < cards.length && cards[i] !== card; i++) res.push(cardData(cards[i]));
        return res;
    }

    // 23-nov: la persiana quedó incompleta (cambió la referencia y su color
    // está vacío, se borró una medida…): fuera el precio anterior.
    function limpiarPrecio(card) {
        card._precioSeq = (card._precioSeq || 0) + 1;
        card.querySelectorAll('.pi-pricerow, .pi-discrow, .pi-totalrow, .pi-desgloserow').forEach(function (e) {
            e.classList.add('d-none');
        });
        card.querySelectorAll('.safra-price[data-price-for]').forEach(function (el) {
            el.innerHTML = '';
            el.classList.remove('pi-cambio');
            el.title = '';
        });
        var box = card.querySelector('.pi-sincampo');
        if (box) box.innerHTML = '';
        var pf = card.querySelector('.pi-final');
        if (pf) { pf.textContent = money(0); pf.dataset.price = 0; pf.classList.remove('pi-cambio'); pf.title = ''; }
        updateTotal();
    }

    function fetchPriceSoon(card) {
        clearTimeout(card._precioTimer);
        card._precioTimer = setTimeout(function () { fetchPrice(card); }, 300);
    }

    function fetchPrice(card) {
        var idx = card.getAttribute('data-idx');
        var f = card.querySelector('[name="fabric_id_' + idx + '"]');
        var c = card.querySelector('[name="color_id_' + idx + '"]');
        var w = card.querySelector('[name="width_' + idx + '"]');
        var h = card.querySelector('[name="height_' + idx + '"]');
        // Sprint 1.3 (fila 63): el nombre del producto y la ficha se muestran
        // con la tela elegida, aunque el sistema no pida ancho y alto
        // (Cuadro Lienzo usa «Dimensiones»).
        // 23-nov: sin tela, color o medidas no hay precio que mostrar; se
        // quita el anterior (p. ej. el de la combinación de otras telas).
        // 24-nov (hallazgos R-003/R-005/R-012/R-020): en los sistemas sin tela
        // el precio, la ficha y el tubo se calculan sin ella.
        var sinT = sinTela(card);
        if (!sinT && (!f || !c || !f.value || !c.value)) { limpiarPrecio(card); return; }
        updateProductName(card);
        // 24-nov (hallazgo R-020): los sistemas sin campo Alto (motor tubular
        // ensamblado) se calculan solo con el ancho.
        // Hallazgos R-064/R-068: los sistemas sin campo Ancho (Abrazadera,
        // Cuadro Lienzo) cobran sus opciones sin medidas.
        if (w && (!w.value || (h && !h.value))) { limpiarPrecio(card); return; }
        var seq = card._precioSeq = (card._precioSeq || 0) + 1;
        var sysSel = card.querySelector('.sel-system');
        var cfg = card._safraConfig || {};
        // Estructura por ancho: sistema + accionamiento + tipo de cabezal.
        var motorCb = card.querySelector('[name="has_motor_' + idx + '"]');
        var cabSel = card.querySelector('[name="cabezal_tipo_' + idx + '"]');
        var cabTxt = cabSel && cabSel.value ? ((cabSel.options[cabSel.selectedIndex] || {}).text || '') : '';
        // Perfil seleccionado (peso del perfil para la fórmula de peso máximo).
        var perfilVal = '';
        ['perfil_', 'perfil_sheer_', 'perfileria2_'].some(function (p) {
            var el = card.querySelector('[name="' + p + idx + '"]');
            if (el && el.value) { perfilVal = el.value; return true; }
            return false;
        });
        var motorSel = card.querySelector('[name="motor_' + idx + '"]');
        var unifSel = card.querySelector('select[name="unificacion_mando_' + idx + '"]');
        var unifSent = unifSel ? unifSel.value : '';
        // Sprint 2.1: con varias telas se cobra la más cara.
        var telasExtra = [];
        for (var nt = 2; nt <= 5; nt++) {
            var fT = card.querySelector('[name="fabric_id_' + nt + '_' + idx + '"]');
            var cT = card.querySelector('[name="color_id_' + nt + '_' + idx + '"]');
            if (fT && fT.value) telasExtra.push([fT.value, cT ? cT.value : '']);
        }
        rpc('/cotizador/ajax/precio', {
            fabric_id: f ? f.value : null, color_id: c ? c.value : null, telas: telasExtra,
            width: w ? parseFloat(w.value) : 0, height: h ? parseFloat(h.value) : 0,
            system_id: sysSel ? sysSel.value : null,
            has_motor: !!(motorCb && motorCb.checked),
            cabezal: cabTxt,
            perfil: perfilVal,
            motor: motorSel ? motorSel.value : '',
            unificacion: unifSent,
            // Revisión 27-oct (error 2): la mueve el motor de su tramo.
            motor_secuencia: !!card._motorSecuencia,
            // Sprint 2 de precios: la persiana completa (variables y
            // descuentos), con los mismos nombres de «Guardar línea».
            linea: cardData(card),
            // Reunión 13-nov: descuentos del cliente que eligió el asesor.
            cliente_id: (document.getElementById('safra-cliente-id') || {}).value || null,
            // Tarea 13416 (punto 6): las persianas anteriores, para el
            // descuento del motor en persianas alineadas.
            previas: lineasPrevias(card),
            // 20-nov (Safra): editando, la persiana que viene de la
            // cotización guardada marca en azul los precios que cambiaron.
            quote_id: (document.querySelector('input[name="quote_id"]') || {}).value || null,
            linea_guardada: card._guardada || null,
        })
            .then(function (res) {
                // Una respuesta de antes de cambiar la persiana no se pinta.
                if (seq !== card._precioSeq) return;
                res = res || {};
                var base = res.base != null ? res.base : (res.price || 0);
                var disc = res.discount_pct || 0;
                var final = res.price != null ? res.price : base;
                // Sprint 1.6 (fila 127): Safra Express sube el precio de
                // cada persiana (parámetro safra.express_pct, 15 %).
                final = Math.round(final * expressFactor());
                // Hallazgo R-082 (Safra): la persiana muestra el valor de
                // toda la cantidad (como el resumen); el desglose sigue siendo
                // el de una unidad.
                var cant = cantidadLinea(card);
                var unidad = final;
                final = unidad * cant;
                var q = function (sel) { return card.querySelector(sel); };
                card.querySelectorAll('.pi-ficharow, .pi-availrow, .pi-pricerow, .pi-discrow, .pi-totalrow').forEach(function (e) { e.classList.remove('d-none'); });
                // Imagen del producto almacenada en Odoo (círculo); si no hay, placeholder.
                var imgEl = q('.pi-img');
                if (imgEl) {
                    imgEl.onerror = function () {
                        imgEl.onerror = null;
                        imgEl.classList.add('is-placeholder');
                        imgEl.src = IMG_NOTFOUND;
                    };
                    if (res.image_url) {
                        imgEl.classList.remove('is-placeholder');
                        imgEl.src = res.image_url;
                    } else {
                        imgEl.classList.add('is-placeholder');
                        imgEl.src = IMG_NOTFOUND;
                    }
                }
                var ficha = fichaLimits(card);
                if (!cfg.ficha && res.ficha) ficha = res.ficha;
                var limits = res.limits || {};
                q('.pi-wmin').textContent = (ficha.wmin || 0) + ' mts';
                q('.pi-wmax').textContent = (ficha.wmax || 0) + ' mts';
                q('.pi-hmin').textContent = (ficha.hmin || 0) + ' mts';
                // Sprint 1.3 (fila 66): el alto máximo es el MENOR entre el
                // del producto terminado y el calculado por las fórmulas
                // (espacio al techo / carga del mecanismo).
                var hmaxes = [ficha.hmax, limits.alto_maximo].filter(function (v) { return v != null && v > 0; });
                q('.pi-hmax').textContent = (hmaxes.length ? Math.min.apply(null, hmaxes) : 0) + ' mts';
                // Avisos de las fórmulas de alto/peso máximo.
                var warns = [];
                // Reunión 09-nov (fila 68): si manual no se puede pero con motor
                // sí (por ancho, alto o peso), se pide marcar el motor.
                // Revisión 10-nov: el alto máximo, «debe ir motorizada» y el
                // peso contra la carga máxima salen de sus reglas de
                // Validaciones (V_ALTO_MAXIMO, V_REQUIERE_MOTOR, V_PESO_MAXIMO,
                // V_PESO_SIN_CARGA) en los avisos de la ficha (syncAvisosFicha).
                // Reunión 15-oct (fila 68): el tubo sin existencias de sus
                // insumos lo avisa su regla de Validaciones (V_TUBO_SIN_INSUMO,
                // acta del 30-oct), en syncAvisosFicha.
                var warnRow = q('.pi-warnrow');
                // Nota informativa del kit motorizado (Somfy: se compra completo).
                if (res.kit && res.kit.nota) {
                    warns.push('__NOTE__' + res.kit.nota);
                }
                // Revisión cálculo de tubo (27-oct, error 6): el tubo subió
                // porque el alto no alcanzaba con el calculado por el ancho.
                if (res.tubo && res.tubo.subio_de) {
                    warns.push('__NOTE__Por el alto, el tubo pasa de ' + res.tubo.subio_de +
                               ' a ' + res.tubo.base + '.');
                }
                // Tarea 10524: la persiana sin motor que mueve el motor de su
                // secuencia se lee en la fila Motor (la configuración del motor).
                pintarCuadro(card, res.cuadro || [], res.tubo && res.tubo.efectivo,
                    hasMotorCard(card) || !!card._motorSecuencia, !hasMotorCard(card) && !!card._motorSecuencia);
                if (warns.length) {
                    q('.pi-warnings').innerHTML = warns.map(function (t) {
                        var isNote = t.indexOf('__NOTE__') === 0;
                        return '<div class="' + (isNote ? 'pi-kitnote' : 'pi-warning') + '">' + esc(isNote ? t.slice(8) : t) + '</div>';
                    }).join('');
                    warnRow.classList.remove('d-none');
                } else {
                    q('.pi-warnings').innerHTML = '';
                    warnRow.classList.add('d-none');
                }
                applyKit(card, idx, res.kit);
                // Sprint 1.3 (fila 73): tubos mayores para la unificación;
                // si la elegida dejó de aplicar, se recalcula sin ella.
                var tuboAntes = card._tubo && card._tubo.efectivo;
                if (syncUnificacion(card, idx, res.tubo) !== unifSent) fetchPrice(card);
                // Fila 68: con otro tubo cambian las opciones que dependen
                // de él (p. ej. el cabezal cuadrado no va con R24).
                if ((card._tubo && card._tubo.efectivo) !== tuboAntes) evalConditionals(card);
                updateSummary(card);
                // Reunión 28-sep (fila 70): el Mecanismo es solo el cálculo de
                // la tabla de estructura (ancho, motor, cabezal); ya no hay
                // texto fijo configurado en el sistema.
                var mechEl = q('.pi-mech');
                if (mechEl) {
                    mechEl.textContent = res.mechanism || 'Sin estructura para estas medidas';
                    mechEl.classList.toggle('pi-mech-pend', !res.mechanism);
                }
                // 19-nov (Safra): el encabezado es el de la tela (el primer
                // renglón de «cómo se calculó»); sin ese dato, el de antes.
                var telaLista = res.tela_lista || base;
                var telaPct = res.tela_lista ? (res.tela_pct || 0) : disc;
                var telaNeto = res.tela_lista ? (res.tela_neto || 0) : (res.price != null ? res.price : base);
                telaLista = telaLista * cant;
                telaNeto = telaNeto * cant;
                q('.pi-base').innerHTML = telaPct ? '<span class="price-strike">' + money(telaLista) + '</span>' : money(telaLista);
                // Sprint 2.1: cómo salió el precio base, o el aviso de que
                // la tela no tiene precio en la lista vigente.
                var detEl = q('.pi-precio-detalle');
                if (detEl) {
                    detEl.textContent = (res.precio_detalle || '') +
                        (cant > 1 && res.precio_detalle && !res.sin_precio ? ' · × ' + cant + ' und' : '');
                    detEl.classList.toggle('safra-warn', !!res.sin_precio);
                }
                // Sprint 2 de precios: cómo se calculó, concepto por concepto.
                pintarDesglose(card, res.desglose || [], res.descuento_origen || '', res.avisos_precio || [], cant);
                pintarSinCampo(card, res.sin_campo || [], res.sin_campo_antes || {}, cant);
                pintarPrecioCampos(card, porCantidad(res.por_campo, cant), res.campos_precio || [],
                                   porCantidad(res.por_campo_lista, cant), res.por_campo_pct || {},
                                   res.por_campo_nota || {});
                marcarCambios(card, porCantidad(res.por_campo_antes, cant));
                var expPct = Math.round((expressFactor() - 1) * 100);
                q('.pi-discbadge').textContent = 'Descuento ' + telaPct + ' %';
                q('.pi-telaneto').textContent = money(telaNeto);
                q('.pi-totalnota').textContent = 'Tela y accesorios' + (expPct ? ' · Safra Express +' + expPct + ' %' : '') +
                    (cant > 1 ? ' · ' + cant + ' und × ' + money(unidad) : '');
                var pf = q('.pi-final'); pf.textContent = money(final); pf.dataset.price = final;
                var antes = res.precio_antes != null ? res.precio_antes * cant : null;
                pf.classList.toggle('pi-cambio', antes != null);
                pf.title = antes != null ? 'Cuando se guardó la cotización: ' + money(Math.round(antes * expressFactor())) : '';
                if (antes != null) {
                    q('.pi-totalnota').textContent += ' · En azul, lo que cambió desde que se guardó (antes ' +
                        money(Math.round(antes * expressFactor())) + ')';
                }
                // El encabezado de la persiana, con el precio que se acaba de pintar.
                updateSummary(card);
                updateTotal();
            });
    }

    function pintarDesglose(card, conceptos, origen, avisos, cant) {
        var row = card.querySelector('.pi-desgloserow');
        var box = card.querySelector('.pi-desglose');
        if (!row || !box) return;
        row.classList.toggle('d-none', !conceptos.length && !avisos.length);
        var html = '';
        if (conceptos.length) {
            html += '<details class="pi-desglose-det"><summary>Ver cómo se calculó el precio' +
                (origen ? ' (descuento ' + esc(origen) + ')' : '') +
                (cant > 1 ? ' · valores de 1 und (× ' + cant + ' en el total)' : '') + '</summary>' +
                '<table class="pi-cuadro-tabla"><thead><tr><th>Concepto</th><th>Cálculo</th><th>Valor</th></tr></thead><tbody>';
            conceptos.forEach(function (c) {
                html += '<tr><td>' + esc(c.concepto) + '</td><td>' + esc(c.calculo) + '</td><td class="text-end">' +
                    money(Math.round(c.valor)) + '</td></tr>';
            });
            html += '</tbody></table></details>';
        }
        avisos.forEach(function (a) { html += '<div class="safra-warn small">' + esc(a) + '</div>'; });
        box.innerHTML = html;
    }

    // 19-nov (Safra): además del desglose, cada cálculo va junto a su campo
    // (pintarPrecioCampos) y lo que no tiene campo, en su propio renglón.

    function pintarSinCampo(card, items, antes, cant) {
        var box = card.querySelector('.pi-sincampo');
        if (!box) return;
        cant = cant || 1;
        antes = porCantidad(antes, cant);
        box.innerHTML = items.map(function (c) {
            var cambio = Object.prototype.hasOwnProperty.call(antes, c.concepto);
            return '<div class="safra-row pi-sincampo-row"><div class="safra-label">' + esc(c.concepto) + '</div>' +
                '<div class="safra-control"></div>' +
                '<div class="safra-price' + (cambio ? ' pi-cambio' : '') + '"' +
                (cambio ? ' title="' + esc(textoAntes(antes[c.concepto])) + '"' : '') + '>' + esc(money(Math.round(c.valor) * cant)) +
                (c.calculo ? '<small class="pi-campo-calc">' + esc(c.calculo + (cant > 1 ? ' · × ' + cant + ' und' : '')) +
                 '</small>' : '') + '</div></div>';
        }).join('');
    }

    // Revisión cálculo de tubo (27-oct, error 6): cuadro del «?» junto al
    // alto máximo, con lo que permite cada tubo para las medidas digitadas.
    function hasMotorCard(card) {
        var cb = card.querySelector('[name="has_motor_' + card.getAttribute('data-idx') + '"]');
        return !!(cb && cb.checked);
    }

    function pintarCuadro(card, filas, actual, conMotor, motorDeSecuencia) {
        var btn = card.querySelector('.pi-cuadro-btn');
        var row = card.querySelector('.pi-cuadrorow');
        var box = card.querySelector('.pi-cuadro');
        if (!btn || !row || !box) return;
        btn.classList.toggle('d-none', !filas.length);
        if (!filas.length) { row.classList.add('d-none'); return; }
        var n = function (v, suf) { return v == null ? '—' : String(v).replace('.', ',') + suf; };
        var html = '<table class="pi-cuadro-tabla"><thead><tr><th>Accionamiento</th><th>Tubo</th>' +
            '<th>Alto máximo</th><th>Peso persiana</th><th>Carga máxima</th><th>Cumple</th></tr></thead><tbody>';
        filas.forEach(function (f) {
            var esta = f.tubo === actual && (f.accionamiento === 'Motor') === conMotor;
            html += '<tr class="' + (esta ? 'actual' : '') + '"><td>' + esc(f.accionamiento) + '</td><td>' + esc(f.tubo) +
                (esta ? ' <small>(esta persiana)</small>' : '') + '</td><td>' + n(f.alto_maximo, ' m') + '</td><td>' +
                n(f.peso_total, ' g') + '</td><td>' + n(f.carga_maxima, ' g') + '</td><td>' +
                (f.cumple ? 'Sí' : 'No') + '</td></tr>';
        });
        html += '</tbody></table>';
        if (motorDeSecuencia) {
            html += '<p class="pi-cuadro-nota">Esta persiana no lleva motor: la mueve el motor de su secuencia, ' +
                'así que sus límites son los de la fila Motor.</p>';
        }
        box.innerHTML = html;
        if (!btn._listo) {
            btn._listo = true;
            btn.addEventListener('click', function () { row.classList.toggle('d-none'); });
        }
    }

    // Sprint 1.3 (fila 73, reunión 17-sep): la Unificación Mando solo ofrece
    // tubos MAYORES al calculado por el ancho (orden de la tabla de
    // estructura del sistema); al elegir uno se recalculan Tubo, Soporte,
    // Mecanismo y límites. Devuelve el valor que quedó.
    function syncUnificacion(card, idx, tubo) {
        card._tubo = tubo || null;
        var sel = card.querySelector('select[name="unificacion_mando_' + idx + '"]');
        if (!sel) return '';
        var mayores = (tubo && tubo.mayores) || [];
        var cur = sel.value;
        var vacio = !tubo ? 'Se calcula con las medidas'
            : (mayores.length ? 'Sin unificar (tubo ' + tubo.base + ')' : 'No hay tubos mayores a ' + tubo.base);
        var html = '<option value="">' + esc(vacio) + '</option>';
        mayores.forEach(function (t) { html += '<option value="' + esc(t) + '">' + esc(t) + '</option>'; });
        // Revisión 27-oct (error 2): el tubo motorizado de la secuencia en
        // una persiana manual no está entre sus mayores, pero el servidor
        // lo aplicó (es el efectivo): se conserva.
        var efectivo = tubo && cur && tubo.efectivo === cur && mayores.indexOf(cur) === -1;
        if (efectivo) html += '<option value="' + esc(cur) + '">' + esc(cur) + '</option>';
        sel.innerHTML = html;
        sel.value = (mayores.indexOf(cur) !== -1 || efectivo) ? cur : '';
        // Lo que eligió el usuario en esta persiana (o lo que traía al
        // abrirla); lo que llega por la secuencia no cuenta como elegido.
        if (card._unifManual === undefined) card._unifManual = sel.value;
        syncUnificacionSecuencias();
        return sel.value;
    }

    // En persianas con Mismo cabezal la unificación es obligatoria: toda la
    // secuencia va con el tubo mayor de sus persianas. Reunión 15-oct (fila
    // 73): el campo sigue editable para pedir un tubo aún mayor (nunca uno
    // menor) y ese tubo se aplica a toda la secuencia. El servidor aplica
    // la misma regla al validar y guardar.
    function syncUnificacionSecuencias() {
        var grupos = {};
        document.querySelectorAll('#lines-container .safra-line').forEach(function (card) {
            var idx = card.getAttribute('data-idx');
            var sel = card.querySelector('select[name="unificacion_mando_' + idx + '"]');
            if (!sel) return;
            var sh = card.querySelector('[name="same_header_' + idx + '"]');
            var nombre = ((card.querySelector('[name="sequence_name_' + idx + '"]') || {}).value || '').trim().toLowerCase();
            var enSec = !!(sh && sh.checked && nombre);
            sel.title = enSec ? 'En secuencia, todas las persianas van con el tubo mayor; puede elegir uno mayor y se aplica a toda la secuencia.' : '';
            if (!enSec || !card._tubo) {
                // Fuera de la secuencia ya no la mueve el motor de un tramo.
                if (card._motorSecuencia) { card._motorSecuencia = false; fetchPrice(card); }
                return;
            }
            (grupos[nombre] = grupos[nombre] || []).push({ card: card, sel: sel });
        });
        // Revisión cálculo de tubo (27-oct, errores 2, 3 y 6): el tubo de la
        // secuencia lo calcula el servidor, igual que al guardar (tubo mayor,
        // tramos con soportes dependientes como una sola persiana y tubo
        // motorizado si hay motor).
        var lineas = [];
        Object.keys(grupos).forEach(function (k) {
            grupos[k].forEach(function (x) {
                lineas.push({
                    idx: x.card.getAttribute('data-idx'),
                    system_id: (x.card.querySelector('.sel-system') || {}).value || null,
                    campos: camposLinea(x.card),
                    unificacion: x.card._unifManual || '',
                });
            });
        });
        if (!lineas.length) return;
        clearTimeout(syncUnificacionSecuencias._timer);
        syncUnificacionSecuencias._timer = setTimeout(function () {
            var turno = (syncUnificacionSecuencias._turno || 0) + 1;
            syncUnificacionSecuencias._turno = turno;
            rpc('/cotizador/ajax/unificar', { lineas: lineas }).then(function (res) {
                if (turno !== syncUnificacionSecuencias._turno) return;
                Object.keys(res || {}).forEach(function (idx) {
                    var card = document.querySelector('#lines-container .safra-line[data-idx="' + idx + '"]');
                    var sel = card && card.querySelector('select[name="unificacion_mando_' + idx + '"]');
                    var want = (res[idx] && res[idx].tubo) || '';
                    var motor = !!(res[idx] && res[idx].motor);
                    if (!sel || (sel.value === want && !!card._motorSecuencia === motor)) return;
                    card._motorSecuencia = motor;
                    if (want && !Array.prototype.some.call(sel.options, function (o) { return o.value === want; })) {
                        sel.add(new Option(want, want));
                    }
                    sel.value = want;
                    fetchPrice(card);
                });
            }).catch(function () { /* sin respuesta: queda lo que había */ });
        }, 300);
    }

    function applyKit(card, idx, kit) {
        // Sprint 1.2 (comentario del 15-oct): los controles del motor salen
        // de la referencia de controles (columna Motores) y el módulo RF y el
        // cargador de la línea del motor; el kit queda como respaldo mientras
        // no haya referencia de controles.
        card._lastKit = kit || card._lastKit || null;
        kit = card._lastKit;
        var mm = card._motorMaestro;
        var ctrl = card.querySelector('[name="control_' + idx + '"]');
        if (ctrl) {
            if (!ctrl._allOptions) {
                ctrl._allOptions = Array.prototype.map.call(ctrl.options, function (o) {
                    return { value: o.value, text: o.text };
                });
            }
            var current = ctrl.value;
            var antes = current;
            // Pendientes 24-sep (16.2): siempre se ofrece «Sin control»
            // para tomar un canal libre del control de otra persiana.
            var sinControl = '<option value="0">Sin control (canal de otra persiana)</option>';
            if (mm && ((mm.controls && mm.controls.length) || mm.desde_referencias)) {
                // Reunión 13-oct (fila 56): con la referencia de controles,
                // una línea sin producto es «Sin control» con su etiqueta.
                var propios = (mm.controls || []).filter(function (c) { return c.value !== '0'; });
                var sinRef = (mm.controls || []).filter(function (c) { return c.value === '0'; })[0];
                ctrl.innerHTML = '<option value="">-- Seleccione uno --</option>' +
                    (sinRef ? '<option value="0">' + esc(sinRef.label) + '</option>' : sinControl) +
                    propios.map(function (c) {
                        // Acta del 30-oct (Tubo, punto 8): sin existencias, en gris.
                        var off = c.available === 0;
                        return '<option value="' + esc(c.value) + '" data-canales="' + (c.canales || 0) + '"' +
                            (off ? ' data-sin-stock="1" disabled' : '') + '>' +
                            esc(c.label) + (off ? SIN_STOCK : '') + '</option>';
                    }).join('');
            } else {
                var allowed = (kit && kit.controls && kit.controls.length) ? kit.controls : null;
                ctrl.innerHTML = ctrl._allOptions.filter(function (o) {
                    return !allowed || !o.value || o.value === '0' || allowed.indexOf(o.value) !== -1;
                }).map(function (o) {
                    return '<option value="' + esc(o.value) + '">' + esc(o.text) + '</option>';
                }).join('');
                if (!Array.prototype.some.call(ctrl.options, function (o) { return o.value === '0'; })) {
                    ctrl.insertAdjacentHTML('beforeend', sinControl);
                }
            }
            if (!current && card._pendingControl) current = card._pendingControl;
            // Sin control elegido (o con el que puso el
            // motor anterior), el control por defecto del motor.
            if (mm && mm.control_defecto && !card._pendingControl && (!current || current === card._ctrlDefecto)) {
                current = mm.control_defecto;
                card._ctrlDefecto = mm.control_defecto;
            }
            ctrl.value = Array.prototype.some.call(ctrl.options, function (o) { return o.value === current; }) ? current : '';
            if (ctrl.value && ctrl.value === card._pendingControl) card._pendingControl = null;
            // El control por defecto carga sus canales y su precio como si lo eligiera el cliente.
            if (ctrl.value && ctrl.value === card._ctrlDefecto && ctrl.value !== antes) {
                ctrl.dispatchEvent(new Event('change', { bubbles: true }));
            } else if (ctrl.value !== antes) {
                // Al abrir una cotización, el control guardado llega cuando
                // ya se pidió el precio (sin control): se vuelve a pedir.
                fetchPriceSoon(card);
            }
        }
        // Interruptor solo cuando el motor lo trae; pregunta de cargador
        // solo para motores de batería (maestro primero, kit de respaldo).
        var toggleKit = function (code, show) {
            var wrap = card.querySelector('.safra-field[data-field="' + code + '"]');
            if (!wrap) return;
            wrap.classList.toggle('kit-hidden', !show);
            // 13-oct: lo que el motor oculta no viaja con valor (p. ej. un
            // «sin» por defecto en el Módulo RF de un motor que no lo usa).
            if (!show) {
                wrap.querySelectorAll('select, input').forEach(function (el) {
                    if (el.type === 'checkbox') el.checked = false;
                    else if (el.value) el.value = '';
                });
            }
        };
        // Revisión 17-sep: sin motor elegido ni interruptor ni cargador.
        var motorVal = fieldValue(card, 'motor');
        if (mm) {
            toggleKit('interruptor_rf', !!motorVal && !!mm.interruptor);
            toggleKit('requires_charger', !!motorVal && !!mm.cargador);
        } else {
            toggleKit('interruptor_rf', !!motorVal && (!kit || !!kit.interruptor));
            toggleKit('requires_charger', !!motorVal && (!kit || !!kit.aplica_cargador));
        }
        // Reunión 13-oct (filas 56-57): Control y Canal van con el motor y
        // se ocultan si el Módulo de Control RF responde «Sin interruptor»
        // (cuando el motor hace esa pregunta). Hallazgo R-078: mientras el
        // interruptor no se elija, tampoco se ofrece el control.
        var conMotor = !!motorVal && motorVal !== '0' && motorVal !== 'sin';
        var verControl = conMotor && !rfSinInterruptor(card, idx);
        ['control', 'control_channel'].forEach(function (code) { toggleKit(code, verControl); });
        syncAllChannels();
    }

    // ¿El Módulo de Control RF está a la vista y sin interruptor: sin
    // elegir (hallazgo R-078) o respondido «Sin interruptor» (valor 'sin'
    // del catálogo o línea de referencia sin producto)?
    function rfSinInterruptor(card, idx) {
        var wrap = card.querySelector('.safra-field[data-field="interruptor_rf"]');
        if (!wrap || wrap.classList.contains('kit-hidden') || wrap.classList.contains('d-none')) return false;
        var op = selectedOption(card, 'interruptor_rf');
        return !(op && op.value) || op.value === 'sin' || op.getAttribute('data-sin') === '1';
    }

    // Pendientes 24-sep (16.2): control/canal son estado compartido del
    // pedido — al cambiar uno, o al borrar o cambiar de sistema una
    // persiana, se refrescan los canales de TODAS.
    function syncAllChannels() {
        document.querySelectorAll('#lines-container .safra-line').forEach(function (c2) {
            syncControlChannel(c2, c2.getAttribute('data-idx'));
        });
    }

    // Pendientes 24-sep (16.1): el Canal del Control lista 1..N según la
    // U_Cantidad de canales del control elegido; sin dato, se conserva la
    // lista estática del catálogo.
    function syncControlChannel(card, idx) {
        var chan = card.querySelector('[name="control_channel_' + idx + '"]');
        if (!chan) return;
        chan.disabled = false;
        var ctrl = card.querySelector('[name="control_' + idx + '"]');
        // Pendientes 24-sep (16.2): «Sin control» toma un canal LIBRE del
        // control de otra persiana del mismo sistema; los tomados se
        // muestran deshabilitados indicando quién los usa.
        // Canales del pedido (mismo sistema): el máximo de los controles
        // multicanal y quién tomó cada canal. 13-oct: la persiana se nombra
        // por su posición en pantalla (el índice interno se descuadra al
        // borrar líneas).
        var mySys = (card.querySelector('.sel-system') || {}).value;
        var maxN = 0, taken = {}, takenSin = {};
        document.querySelectorAll('#lines-container .safra-line').forEach(function (c2, pos) {
            if (((c2.querySelector('.sel-system') || {}).value) !== mySys) return;
            var i2 = c2.getAttribute('data-idx');
            var ct2 = c2.querySelector('[name="control_' + i2 + '"]');
            var ch2 = c2.querySelector('[name="control_channel_' + i2 + '"]');
            if (ct2 && ct2.value && ct2.value !== '0' && ct2.selectedIndex >= 0) {
                // Solo un control MULTICANAL presta canales (13-oct).
                var op2 = ct2.options[ct2.selectedIndex];
                var n2 = parseInt(op2 && op2.getAttribute('data-canales'), 10) || 0;
                if (n2 > 1) maxN = Math.max(maxN, n2);
            }
            if (c2 !== card && ch2 && ch2.value && ch2.value !== '0') {
                taken[ch2.value] = pos + 1;
                if (ct2 && ct2.value === '0') takenSin[ch2.value] = pos + 1;
            }
        });
        if (ctrl && ctrl.value === '0') {
            var cur0 = chan.value;
            if (!maxN) {
                chan.innerHTML = '<option value="">Asigne primero un control multicanal a otra persiana del pedido</option>';
                return;
            }
            var h = '<option value="">-- Seleccione canal libre --</option>';
            for (var k = 1; k <= maxN; k++) {
                h += taken[k]
                    ? '<option value="' + k + '" disabled>Canal ' + k + ' — tomado por Persiana ' + taken[k] + '</option>'
                    : '<option value="' + k + '">Canal ' + k + '</option>';
            }
            chan.innerHTML = h;
            chan.value = (cur0 && !taken[cur0] && parseInt(cur0, 10) <= maxN) ? cur0 : '';
            return;
        }
        // Reunión 13-oct (fila 57): los canales salen del control elegido
        // (columna Canales de su línea en Referencias). Monocanal: no se
        // pide canal; multicanal: canal obligatorio 1..N. Ya no existe
        // «Sin canal».
        var canales = 0;
        if (ctrl && ctrl.value && ctrl.selectedIndex >= 0) {
            var op = ctrl.options[ctrl.selectedIndex];
            canales = parseInt(op && op.getAttribute('data-canales'), 10) || 0;
        }
        var current = chan.value;
        if (!ctrl || !ctrl.value) {
            chan.innerHTML = '<option value="">Elija primero el control</option>';
            chan.disabled = true;
            return;
        }
        if (canales <= 1) {
            chan.innerHTML = '<option value="">Monocanal: no requiere canal</option>';
            chan.disabled = true;
            return;
        }
        // Tarea 13104: mientras el usuario no elija, el canal es el «Valor
        // por defecto» del Catálogo de campos (Canal 1), si el control lo
        // tiene y no lo tomó otra persiana.
        if (!chan._oyeCambio) {
            chan._oyeCambio = true;
            chan.addEventListener('change', function () { chan._canalElegido = true; });
        }
        var defecto = chan.getAttribute('data-default');
        if (!current && defecto && !chan._canalElegido) current = defecto;
        var html = '<option value="">-- Seleccione el canal --</option>';
        for (var i = 1; i <= canales; i++) {
            html += (takenSin[i] && String(i) !== current)
                ? '<option value="' + i + '" disabled>Canal ' + i + ' — tomado por Persiana ' + takenSin[i] + '</option>'
                : '<option value="' + i + '">Canal ' + i + '</option>';
        }
        chan.innerHTML = html;
        chan.value = Array.prototype.some.call(chan.options, function (o) { return o.value === current && !o.disabled; }) ? current : '';
    }

    // Pendientes 24-sep (14.1/15.1/17.1): al elegir motor se consultan sus
    // asociaciones del maestro (controles, módulo RF, cargador).
    function applyMotorMaestro(card, idx) {
        var motorVal = fieldValue(card, 'motor');
        card._motorMaestro = null;
        if (!motorVal || motorVal === '0' || motorVal === 'sin') {
            applyKit(card, idx, null);
            return;
        }
        rpc('/cotizador/ajax/motor_extras', { motor: motorVal,
                system_id: (card.querySelector('.sel-system') || {}).value || null }).then(function (res) {
            if (res && (res.interruptor !== undefined || (res.controls && res.controls.length))) {
                card._motorMaestro = res;
            }
            applyKit(card, idx, null);
        }).catch(function () { applyKit(card, idx, null); });
    }

    // Revisión sprint 1 (f15/f76): al marcar «Mismo cabezal o soporte
    // intermedio», Alineado se marca por defecto y la Posición del mando
    // queda inhabilitada (la define la secuencia).
    // Reunión 09-oct (fila 13): con Mismo cabezal todo va alineado (misma
    // tela, mismos cálculos de tubo) — Alineado queda marcado y bloqueado.
    // Lado del mando que define la secuencia: el del soporte «Mando» de la
    // persiana. Como el servidor (R-057), solo en los campos con las
    // opciones izquierda y derecha; vacío si el mando va en otra persiana.
    function mandoDeSecuencia(card, mp) {
        var lado = fieldValue(card, 'soporte_izq') === 'MANDO' ? 'izquierda'
            : (fieldValue(card, 'soporte_der') === 'MANDO' ? 'derecha' : '');
        var hay = function (v) {
            return Array.prototype.some.call(mp.options, function (o) { return o.value === v; });
        };
        return lado && hay('izquierda') && hay('derecha') ? lado : '';
    }

    function syncSameHeader(card, idx) {
        var sh = card.querySelector('[name="same_header_' + idx + '"]');
        if (!sh) return;
        var on = sh.checked;
        var al = card.querySelector('[name="aligned_' + idx + '"]');
        var altg = al && al.closest('.safra-toggle');
        if (on && al && !al.checked) {
            al.checked = true;
            if (altg) {
                altg.classList.add('on');
                var txt = altg.querySelector('.safra-toggle-text');
                if (txt) txt.textContent = 'Sí';
            }
        }
        if (altg) {
            altg.classList.toggle('locked', on);
            altg.setAttribute('aria-disabled', on ? 'true' : 'false');
            altg.title = on ? 'Con «Mismo cabezal» la persiana siempre va alineada.' : '';
        }
        var mp = card.querySelector('[name="mando_position_' + idx + '"]');
        if (mp) {
            // Reunión 30-oct (fila 77): con Mismo cabezal el mando lo define
            // la secuencia; la marca evita que el candado de la tela lo
            // vuelva a habilitar al quedar lista la tela (pasaba al abrir una
            // cotización guardada: la primera persiana quedaba editable).
            mp.dataset.lockSameHeader = on ? '1' : '';
            // 03-dic (COT-SAF-00271): con Mismo cabezal se ve el lado que le
            // dio la secuencia (el mismo que guarda el servidor, R-057) y, si
            // no tiene, por qué está vacío.
            var vacia = mp.querySelector('option[value=""]');
            if (vacia && !vacia.dataset.textoOriginal) vacia.dataset.textoOriginal = vacia.textContent;
            if (on) {
                mp.disabled = true;
                var conSoportes = !!(fieldValue(card, 'soporte_izq') || fieldValue(card, 'soporte_der'));
                mp.value = mandoDeSecuencia(card, mp);
                if (vacia) {
                    vacia.textContent = conSoportes ? 'Sin mando en esta persiana (lo lleva otra de la secuencia)'
                                                    : 'Lo define Configurar Secuencia';
                }
            } else if (mp.closest('.flow-locked')) {
                mp.dataset.flowDisabled = '1';
            } else {
                mp.disabled = false;
            }
            if (!on && vacia) vacia.textContent = vacia.dataset.textoOriginal;
        }
        // Pendientes 24-sep (4.2): con Mismo cabezal el nombre de la
        // secuencia es obligatorio.
        var sq = card.querySelector('[name="sequence_name_' + idx + '"]');
        if (sq) {
            if (on) sq.setAttribute('required', 'required');
            else sq.removeAttribute('required');
            var wrap = sq.closest('.safra-field');
            if (wrap) wrap.classList.toggle('req', on);
        }
    }

    // M² de impresión = ancho × alto (solo informativo; el backend recalcula).
    function updatePrintM2(card, idx) {
        var pm = card.querySelector('[name="print_m2_' + idx + '"]');
        if (!pm) return;
        var w = parseFloat((card.querySelector('[name="width_' + idx + '"]') || {}).value) || 0;
        var h = parseFloat((card.querySelector('[name="height_' + idx + '"]') || {}).value) || 0;
        pm.value = (w * h) ? (w * h).toFixed(2) : '';
    }

    // Revisión 17-sep (#19): máximo total de lamas/pantógrafos — con la
    // fórmula configurada, el total se calcula solo (ancho + apertura +
    // accionamiento) y la cantidad queda fija en ese valor.
    function updateMaxLamas(card) {
        var cfg = card._safraConfig || {};
        if (!cfg.max_lamas) return;
        var idx = card.getAttribute('data-idx');
        var el = card.querySelector('[name="quantity_lamas_' + idx + '"]');
        if (!el) return;
        var w = parseFloat(fieldValue(card, 'width')) || 0;
        var ap = fieldValue(card, 'apertura');
        var sys = (card.querySelector('.sel-system') || {}).value;
        if (!w || !ap) { return; }
        var motorVal = fieldValue(card, 'motor');
        var esMotor = fieldValue(card, 'has_motor') === '1' ||
            (!!motorVal && motorVal !== '0' && motorVal !== 'sin');
        rpc('/cotizador/ajax/max_lamas', {
            system_id: sys, width: w, apertura: ap,
            motorized: esMotor, campos: camposLinea(card),
        }).then(function (res) {
            if (res && res.max != null && String(res.max) !== el.value) {
                el.value = res.max;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                evalConditionals(card);
                updateSummary(card);
            }
            if (res && res.max != null) llenarLamasLista(card, idx, res.max);
        });
    }

    // 24-nov (hallazgo R-016): la lista de «Lamas/Telos Tela 1» va de 1 al
    // máximo; si lo elegido pasa el máximo nuevo, queda en el máximo.
    function llenarLamasLista(card, idx, max) {
        var sel = card.querySelector('select[name="lamas_tela_1_' + idx + '"][data-lamas-lista]');
        if (!sel) return;
        var actual = parseInt(sel.value, 10);
        var html = '';
        for (var n = 1; n <= max; n++) html += '<option value="' + n + '">' + n + '</option>';
        sel.innerHTML = html || '<option value="">Sin lamas para este ancho</option>';
        sel.value = String(actual && actual <= max ? actual : max);
        sel.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function bindBody(card) {
        var idx = card.getAttribute('data-idx');
        // Miniaturas de opciones con imagen: clic elige en el select.
        card.querySelectorAll('.opt-thumbs').forEach(function (strip) {
            strip.addEventListener('click', function (e) {
                var item = e.target.closest('.opt-thumb');
                if (!item || item.classList.contains('opt-thumb-disabled')) return;
                // 29-sep (8.3): la imagen del botón YA elegido se amplía
                // con un segundo clic (toda opción con imagen es ampliable).
                if (item.classList.contains('sel') && e.target.tagName === 'IMG') {
                    openLightbox(e.target.src);
                    return;
                }
                var sel = card.querySelector('[name="' + strip.getAttribute('data-for') + '"]');
                if (!sel) return;
                sel.value = item.getAttribute('data-value');
                strip.querySelectorAll('.opt-thumb').forEach(function (t) { t.classList.toggle('sel', t === item); });
                sel.dispatchEvent(new Event('change', { bubbles: true }));
            });
        });
        // Puntos 10-11: selector visual del catálogo de diseños.
        bindDesignPicker(card, idx);
        // P19: botón de la tabla de combinaciones de Panel Track.
        var btnLamas = card.querySelector('.btn-lamas-table');
        btnLamas && btnLamas.addEventListener('click', function () {
            refreshLamasTable(card, idx);
        });
        // «Solo lectura» del Catálogo de campos: las listas tampoco se
        // cambian con el teclado (con el mouse lo impide el CSS).
        card.addEventListener('keydown', function (e) {
            if (e.key !== 'Tab' && e.target.tagName === 'SELECT' && e.target.closest('.fld-solo-lectura')) {
                e.preventDefault();
            }
        });
        // Toggles
        card.querySelectorAll('.safra-toggle').forEach(function (tg) {
            var flip = function () {
                // Fila 13 (09-oct): un interruptor bloqueado no se mueve;
                // tampoco el de un campo «Solo lectura».
                if (tg.classList.contains('locked') || tg.closest('.fld-solo-lectura')) return;
                var on = !tg.classList.contains('on');
                tg.classList.toggle('on', on);
                var cb = tg.querySelector('input[type=checkbox]');
                if (cb) cb.checked = on;
                var txt = tg.querySelector('.safra-toggle-text');
                if (txt) txt.textContent = on ? 'Sí' : 'No';
                // Revisión 27-oct: el interruptor no dispara «change»; sus
                // reglas «Al digitar un campo» (p. ej. Diseño Impresión) se
                // piden aquí.
                card.classList.remove('line-saved');
                checkCampoRules(card, tg);
                evalConditionals(card);
                // 22-dic: las fórmulas de las opciones dependen también de las
                // casillas (p. ej. «Se elige sola si» motorizado en el mando):
                // al quitar el motor, Izquierdo seguía bloqueado.
                syncOpcionesFormula(card);
                updatePrintM2(card, idx);
                // Exhibición cambia los límites de la ficha técnica.
                if (cb && cb.name && cb.name.indexOf('exhibition_') === 0) fetchPrice(card);
                // Sprint 2 de precios: una casilla puede tener precio
                // (estampado, cabezal forrado, felpa…).
                else if (cb && cb.name && cb.name.indexOf('has_motor_') !== 0) fetchPriceSoon(card);
                // "Con Motor" cambia la tabla de estructura de la ficha
                // técnica y el máximo de lamas (fórmula manual vs motor).
                if (cb && cb.name && cb.name.indexOf('has_motor_') === 0) {
                    fetchPrice(card);
                    updateMaxLamas(card);
                    // 13-oct: Control, Canal y Módulo RF esperan al motor.
                    applyMotorMaestro(card, idx);
                }
                // Mismo cabezal: alinea por defecto e inhabilita el mando.
                if (cb && cb.name && cb.name.indexOf('same_header_') === 0) {
                    // Safra (14-dic): al salir de la secuencia la persiana
                    // pierde sus soportes (el servidor también los borra).
                    if (!cb.checked) {
                        ['soporte_izq', 'soporte_der'].forEach(function (c) {
                            var h = card.querySelector('[name="' + c + '_' + idx + '"]');
                            if (h) h.value = '';
                        });
                    }
                    syncSameHeader(card, idx);
                    syncUnificacionSecuencias();
                }
                // El interruptor no dispara «change»: se avisa con un evento
                // propio a quien dependa del pedido completo (segmentos de
                // plano, revalidación en línea).
                tg.dispatchEvent(new CustomEvent('safra:toggle', { bubbles: true, detail: { name: cb ? cb.name : '' } }));
            };
            tg.addEventListener('click', flip);
            tg.addEventListener('keydown', function (e) {
                if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); flip(); }
            });
        });
        // Referencias → colores
        card.querySelectorAll('.sel-fabric').forEach(function (selFabric) {
            selFabric.addEventListener('change', function () {
                // Fase 5.4a: Tela Cabezal Forrado lista las telas de TODO el
                // pedido — refrescar las demás persianas también.
                document.querySelectorAll('#lines-container .safra-line').forEach(function (c) {
                    if (c !== card) smartDependencies(c);
                });
                loadColorsFor(card, selFabric);
                if (selFabric.getAttribute('data-color-target') === 'color_id') {
                    evalConditionals(card); fetchPrice(card);
                }
            });
        });
        var mainColor = card.querySelector('[name="color_id_' + idx + '"]');
        mainColor && mainColor.addEventListener('change', function () { fetchPrice(card); });

        card.querySelectorAll('.line-body').forEach(function (body) {
            body.addEventListener('change', function (e) {
                // Fase 5.4b: cualquier cambio invalida el "guardado" visual.
                card.classList.remove('line-saved');
                checkCampoRules(card, e.target);
                evalConditionals(card);
                syncOpcionesFormula(card);
                // «Valor impresión» (m²) también se
                // llena cuando se activa el diseño después de las medidas.
                updatePrintM2(card, idx);
                // Sprint 1.4 (fila 90): la Tela de Cenefa de las demás
                // persianas lista referencia + color de todo el pedido.
                if (e.target.classList.contains('sel-color')) {
                    document.querySelectorAll('#lines-container .safra-line').forEach(function (c) {
                        if (c !== card) smartDependencies(c);
                    });
                }
                if (e.target.classList.contains('inp-dim')) { updatePrintM2(card, idx); updateDesignAnalysis(card, idx); fetchPrice(card); }
                if (e.target.classList.contains('safra-design-file')) updateDesignAnalysis(card, idx);
                // Revisión 17-sep (#19): ancho/apertura/motor recalculan
                // el máximo total de lamas en los sistemas con fórmula.
                if (e.target.classList.contains('inp-dim') ||
                    e.target.name === 'apertura_' + idx ||
                    e.target.name === 'has_motor_' + idx ||
                    e.target.name === 'motor_' + idx ||
                    // 24-nov (hallazgo R-015): «¿Se usará para?» elige la regla
                    // del sistema (Verticales, Hanas o Vintage).
                    (e.target.tagName === 'SELECT' && !e.target.closest('.safra-field[data-field^="lamas_tela"]') &&
                     (card._safraConfig || {}).max_lamas)) {
                    updateMaxLamas(card);
                }
                // P19: la tabla se recalcula al cambiar ancho, traslape o
                // cantidad de lamas (filtra solo viables). Reunión 09-oct
                // (fila 16): con ancho digitado se muestra sola, sin tener
                // que pulsar «Ver combinaciones posibles».
                // Ancho y alto: la fórmula del sistema puede usar el alto.
                if ((e.target.classList.contains('inp-dim') || e.target.name === 'tamano_traslape_' + idx ||
                    e.target.name === 'quantity_lamas_' + idx) && card.querySelector('.lamas-table-wrap') &&
                    (card.querySelector('.lamas-table-wrap').innerHTML || parseFloat(fieldValue(card, 'width')) > 0)) {
                    refreshLamasTable(card, idx);
                }
                if (e.target.name === 'apertura_' + idx || e.target.name === 'riel_tipo_' + idx) restrictRiel(card, idx);
                // Pendientes 24-sep (7.2/8.1): esos mismos cambios acotan
                // la apertura a las combinaciones fabricables.
                if (e.target.classList.contains('inp-dim') || e.target.name === 'tamano_traslape_' + idx ||
                    e.target.name === 'quantity_lamas_' + idx) {
                    restrictAperturaByCombos(card, idx);
                }
                // El tipo de cabezal y el perfil cambian estructura/fórmulas;
                // el motor cambia el kit (controles, interruptor, cargador).
                if (e.target.name && e.target.name.indexOf('sequence_name_') === 0) syncUnificacionSecuencias();
                // Fila 73: el tubo que el usuario pide en esta persiana manda
                // en toda su secuencia (los cambios por la secuencia no
                // disparan este evento).
                if (e.target.name === 'unificacion_mando_' + idx) {
                    card._unifManual = e.target.value;
                    syncUnificacionSecuencias();
                }
                if (e.target.name && (e.target.name.indexOf('cabezal_tipo_') === 0 ||
                    e.target.name.indexOf('unificacion_mando_') === 0 ||
                    e.target.name.indexOf('perfil') === 0 ||
                    e.target.name === 'motor_' + idx)) fetchPrice(card);
                // Sprint 2 de precios: cualquier opción puede tener precio
                // (cenefa, escuadras, bolsillo, descuento de exhibición…).
                else if (e.target.name && e.target.name.slice(-('_' + idx).length) === '_' + idx &&
                         e.target.type !== 'file' && !e.target.classList.contains('inp-dim')) fetchPriceSoon(card);
                // Pendientes 24-sep (11.5): en los 2 en 1 la Referencia 2 y
                // su color también refrescan el nombre del producto.
                if (e.target.name && /^(fabric_id|color_id)_[2-5]_/.test(e.target.name)) fetchPrice(card);
                // Pendientes 24-sep (14-17): el motor consulta el maestro y
                // el control define los canales disponibles.
                if (e.target.name === 'motor_' + idx) applyMotorMaestro(card, idx);
                // Reunión 13-oct: «Sin interruptor» oculta Control y Canal.
                if (e.target.name === 'interruptor_rf_' + idx) applyKit(card, idx, null);
                // Pendientes 24-sep (16.2): control/canal son estado
                // compartido del pedido — refresca TODAS las persianas.
                if (e.target.name === 'control_' + idx ||
                    e.target.name === 'control_channel_' + idx) syncAllChannels();
                updateSummary(card);
            });
            // Pendientes 24-sep (5.1): bloquear el punto/coma/exponente en
            // los campos enteros y sanear lo pegado.
            body.addEventListener('keydown', function (e) {
                if (e.target.getAttribute && e.target.getAttribute('data-int') === '1' &&
                    ['.', ',', 'e', 'E', '+', '-'].indexOf(e.key) !== -1) e.preventDefault();
            });
            body.addEventListener('input', function (e) {
                if (e.target.getAttribute && e.target.getAttribute('data-int') === '1' &&
                    e.target.value && e.target.value.indexOf('.') !== -1) {
                    e.target.value = e.target.value.split('.')[0];
                }
                if (e.target.classList.contains('fld-input')) evalConditionals(card);
                if (e.target.name && e.target.name.indexOf('sequence_name_') === 0) refreshSequenceList();
                if (e.target.name && e.target.name.indexOf('location_') === 0) refreshLocationList();
            });
        });
    }

    function renderBody(card, config) {
        var body = card.querySelector('.line-body');
        var idx = card.getAttribute('data-idx');
        config = config || {};
        card._safraConfig = config;
        // Telas filtradas por el sistema seleccionado; merge para los flags de tela.
        currentFabrics = config.fabrics || [];
        currentFamilias = config.familias_ref || {};
        currentFabrics.forEach(function (f) { fabricsById[String(f.id)] = f; });
        body.innerHTML = renderConfig(config, idx);
        bindBody(card);
        card._optFormula = {};
        evalConditionals(card);
        syncOpcionesFormula(card);
        // Las aperturas sin fórmula (hoy la Apertura Libre) se ocultan desde
        // que se pinta el formulario, no solo al digitar medidas.
        restrictAperturaByCombos(card, idx);
        // Sprint 1.3: la Unificación Mando se llena con los tubos del cálculo.
        syncUnificacion(card, idx, null);
        setupDynamicTelas(card);
        // 29-sep (8.3): estado inicial de los desplegables con miniatura.
        card.querySelectorAll('.sel-imgdrop').forEach(sidSync);
    }

    function bindCard(card) {
        var selSystem = card.querySelector('.sel-system');
        selSystem && selSystem.addEventListener('change', function () {
            var sid = selSystem.value;
            var body = card.querySelector('.line-body');
            if (!sid) {
                if (body) body.innerHTML = '<div class="safra-empty">Seleccione un sistema para configurar la línea.</div>';
                updateSummary(card);
                return;
            }
            rpc('/cotizador/ajax/config', { system_id: sid }).then(function (config) {
                renderBody(card, config || { fields: [] });
                updateSummary(card);
                syncAllChannels();
            });
        });
        var btnRemove = card.querySelector('.btn-remove-line');
        btnRemove && btnRemove.addEventListener('click', function () {
            // R-071: pide confirmación, igual que el resumen de la cotización.
            var pos = Array.prototype.indexOf.call(
                document.querySelectorAll('#lines-container .safra-line'), card) + 1;
            if (!window.confirm('¿Eliminar la línea ' + pos + '?')) return;
            var form = card.closest('form');
            card.remove(); updateLineNumbers(); updateTotal();
            // Los segmentos libres, los canales tomados y los errores del
            // pedido cambian.
            syncSegmentosPedido();
            syncAllChannels();
            if (form) revalidarEnLinea(form);
        });
        var btnDup = card.querySelector('.btn-duplicate-line');
        btnDup && btnDup.addEventListener('click', function () { duplicateLine(card); });
        // Colapsar / expandir con el encabezado (clic o teclado), sin
        // interferir con los botones de acciones.
        var header = card.querySelector('.line-header');
        var toggleCollapse = function (e) {
            if (e.target.closest('.line-actions')) return;
            // Fase 5.4b: una persiana a la vez — al abrir esta, las demás
            // se colapsan (acordeón).
            if (card.classList.contains('collapsed')) {
                document.querySelectorAll('#lines-container .safra-line').forEach(function (c) {
                    if (c !== card) c.classList.add('collapsed');
                });
            }
            card.classList.toggle('collapsed');
        };
        // Botón Guardar persiana (fase 5.4b)
        var btnSave = card.querySelector('.btn-save-line');
        btnSave && btnSave.addEventListener('click', function () { saveLine(card); });
        header && header.addEventListener('click', toggleCollapse);
        header && header.addEventListener('keydown', function (e) {
            if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggleCollapse(e); }
        });
    }

    function addLine() {
        var container = document.getElementById('lines-container');
        if (!container) return null;
        // El formulario se hace muy extenso (F134): al agregar una persiana
        // se colapsan las anteriores; el encabezado conserva el resumen.
        container.querySelectorAll('.safra-line').forEach(function (c) { c.classList.add('collapsed'); });
        var wrapper = document.createElement('div');
        wrapper.innerHTML = buildLineHtml(lineCount);
        var card = wrapper.firstElementChild;
        card.setAttribute('data-idx', lineCount);
        container.appendChild(card);
        bindCard(card);
        updateLineNumbers();
        lineCount++;
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return card;
    }

    // Duplicar persiana (hoja 1): clona todos los valores de la tarjeta y
    // deja la copia lista para cambiar solo lo necesario.
    function duplicateLine(srcCard) {
        var srcIdx = srcCard.getAttribute('data-idx');
        var suffix = new RegExp('^(.*)_' + srcIdx + '$');
        var values = {};
        srcCard.querySelectorAll('[name]').forEach(function (el) {
            var m = el.name.match(suffix);
            // 25-nov: del archivo (diseño propio) se copia el archivo, no su
            // texto: el navegador no deja escribir el valor de un campo de archivo.
            if (m) values[m[1]] = (el.type === 'checkbox') ? el.checked : (el.type === 'file' ? el.files : el.value);
        });
        var card = addLine();
        if (!card || !values.system_id) return;
        // Sin archivo nuevo, la copia conserva el
        // diseño guardado de la original.
        card._disenoDe = srcCard._disenoDe || null;
        card._disenoNombre = srcCard._disenoNombre || '';
        // Reunión 13-oct: el canal es único por persiana — la copia lo
        // deja por elegir. El control se aplica cuando el motor cargue sus
        // controles (sus opciones llegan después).
        delete values.control_channel;
        // Reunión 02-dic: la copia no se lleva los soportes de la secuencia
        // de la original (salía «soportes dependientes…» en una persiana
        // sola); si entra a una secuencia se configuran otra vez, como en el
        // «Duplicar» del resumen.
        delete values.soporte_izq;
        delete values.soporte_der;
        card._pendingControl = values.control || null;
        var idx = card.getAttribute('data-idx');
        var sel = card.querySelector('.sel-system');
        if (sel) sel.value = values.system_id;
        rpc('/cotizador/ajax/config', { system_id: values.system_id }).then(function (config) {
            renderBody(card, config || { fields: [] });
            applyValues(card, idx, values).then(function () { marcarDisenoGuardado(card); });
        });
    }

    function applyValues(card, idx, values) {
        var colorJobs = [];
        Object.keys(values).forEach(function (code) {
            if (code === 'system_id') return;
            var el = card.querySelector('[name="' + code + '_' + idx + '"]');
            // Revisión 27-oct (error 4): los soportes de la secuencia van en
            // campos ocultos, como los deja el configurador al aplicar.
            if (!el && (code === 'soporte_izq' || code === 'soporte_der')) {
                el = document.createElement('input');
                el.type = 'hidden';
                el.name = code + '_' + idx;
                card.querySelector('.line-body').appendChild(el);
            }
            if (!el) return;
            if (el.type === 'file') {
                var archivos = values[code];
                if (window.FileList && archivos instanceof FileList && archivos.length) {
                    try { el.files = archivos; } catch (e) { /* navegador sin soporte: queda por adjuntar */ }
                }
            } else if (el.type === 'checkbox') {
                el.checked = !!values[code];
                var tg = el.closest('.safra-toggle');
                if (tg) {
                    tg.classList.toggle('on', el.checked);
                    var txt = tg.querySelector('.safra-toggle-text');
                    if (txt) txt.textContent = el.checked ? 'Sí' : 'No';
                }
            } else if (el.classList.contains('sel-fabric')) {
                el.value = values[code];
                var target = el.getAttribute('data-color-target');
                colorJobs.push(loadColorsFor(card, el).then(function () {
                    var c = card.querySelector('[name="' + target + '_' + idx + '"]');
                    if (c && values[target] != null) {
                        c.value = values[target];
                        // Hallazgo R-024: el color guardado puede ser otro rollo
                        // del mismo color: se elige el que muestra la lista.
                        if (!c.value) {
                            var mismo = Array.prototype.filter.call(c.options, function (o) {
                                return (o.getAttribute('data-ids') || '').split(',').indexOf(String(values[target])) !== -1;
                            })[0];
                            if (mismo) c.value = mismo.value;
                        }
                    }
                }));
            } else if (!el.classList.contains('sel-color')) {
                // R-053 / R-067: el Segmento ofrece 1..N según el plano, y al
                // armar la persiana todavía no hay plano elegido (solo trae
                // «Seleccione uno»). Sin su opción el valor guardado se perdía:
                // se agrega y la lista se arma después con el plano ya puesto.
                if (code === 'num_segmento' && el.tagName === 'SELECT' && values[code] &&
                    !Array.prototype.some.call(el.options, function (o) { return o.value === String(values[code]); })) {
                    var opSeg = document.createElement('option');
                    opSeg.value = values[code];
                    opSeg.textContent = values[code];
                    el.appendChild(opSeg);
                }
                el.value = values[code];
            }
        });
        return Promise.all(colorJobs).then(function () {
            evalConditionals(card);
            // Al editar o duplicar,
            // las opciones que se eligen por imagen (Tipo de Plano…) se veían
            // sin marcar aunque el valor estaba: se pintan con lo elegido.
            sincronizarImagenes(card);
            updatePrintM2(card, idx);
            // Reabre los pares de tela que traían valor en el duplicado.
            setupDynamicTelas(card);
            // Refleja el diseño elegido (check propio / vista previa).
            syncDesignPicker(card, idx);
            updateDesignAnalysis(card, idx);
            syncSameHeader(card, idx);
            updateMaxLamas(card);
            fetchPrice(card);
            updateSummary(card);
            applyMotorMaestro(card, idx);
        });
    }

    function parseJSON(id, fallback) {
        var el = document.getElementById(id);
        if (!el) return fallback;
        try { return JSON.parse(el.textContent || ''); } catch (e) { return fallback; }
    }

    // Listas desplegables con texto libre (F14 / F6): espacios sugeridos y
    // secuencias ya digitadas en otras persianas.
    function ensureDatalists() {
        if (!document.getElementById('safra-espacios')) {
            var dl = document.createElement('datalist');
            dl.id = 'safra-espacios';
            document.body.appendChild(dl);
        }
        if (!document.getElementById('safra-secuencias')) {
            var dl2 = document.createElement('datalist');
            dl2.id = 'safra-secuencias';
            document.body.appendChild(dl2);
        }
        refreshSequenceList();
        refreshLocationList();
        // Al entrar a Localización o Nombre secuencia la lista se arma con lo
        // digitado hasta ese momento en las demás persianas (las que vienen
        // de una cotización guardada se cargan después de crear la lista).
        document.addEventListener('focusin', function (e) {
            var n = (e.target && e.target.name) || '';
            if (n.indexOf('location_') === 0) refreshLocationList();
            else if (n.indexOf('sequence_name_') === 0) refreshSequenceList();
        });
    }

    // R-052: Localización sugiere «Espacio 1…10» y también los nombres que ya
    // se escribieron en otras persianas de la misma cotización.
    function refreshLocationList() {
        var dl = document.getElementById('safra-espacios');
        if (!dl) return;
        var seen = {}, html = '';
        document.querySelectorAll('[name^="location_"]').forEach(function (el) {
            var v = (el.value || '').trim();
            if (v && !seen[v]) { seen[v] = 1; html += '<option value="' + esc(v) + '"></option>'; }
        });
        for (var i = 1; i <= 10; i++) {
            var s = 'Espacio ' + i;
            if (!seen[s]) html += '<option value="' + s + '"></option>';
        }
        dl.innerHTML = html;
    }

    function refreshSequenceList() {
        var dl = document.getElementById('safra-secuencias');
        if (!dl) return;
        var seen = {}, html = '';
        document.querySelectorAll('[name^="sequence_name_"]').forEach(function (el) {
            var v = (el.value || '').trim();
            if (v && !seen[v]) { seen[v] = 1; html += '<option value="' + esc(v) + '"></option>'; }
        });
        for (var i = 1; i <= 10; i++) {
            var s = 'Secuencia ' + i;
            if (!seen[s]) html += '<option value="' + s + '"></option>';
        }
        dl.innerHTML = html;
    }

    // Barrido de la matriz (fila 124): lo que va en la columna «Nombre» del
    // resumen y no se repite en «Características» (como el servidor).
    var RESUMEN_EN_NOMBRE = { system_id: 1, width: 1, height: 1, quantity: 1, fabric_id: 1, color_id: 1, sequence_name: 1 };
    [2, 3, 4, 5].forEach(function (n) { RESUMEN_EN_NOMBRE['fabric_id_' + n] = 1; RESUMEN_EN_NOMBRE['color_id_' + n] = 1; });

    // Características de la persiana para el resumen: los campos visibles
    // con valor, primero los que tienen «Orden en el resumen» (como el
    // portal actual de Safra) y después en el orden del formulario.
    // R-091: lo que va con cada tela en el Nombre del resumen (como el servidor).
    var RESUMEN_TELAS = { quantity_lamas: 1, coordinado: 1 };
    [1, 2, 3, 4, 5].forEach(function (n) {
        RESUMEN_TELAS['lamas_tela_' + n] = 1;
        if (n > 1) RESUMEN_TELAS['coordinado_tela_' + n] = 1;
    });

    // Lado del mando de la persiana con motor, como en el resumen de «Mis
    // cotizaciones»: 'izquierdo', 'derecho' o '' si no se sabe.
    function ladoMandoMotor(card, idx, row) {
        var sh = card.querySelector('[name="same_header_' + idx + '"]');
        if (sh && sh.checked) {
            return fieldValue(card, 'soporte_izq') === 'MOTOR' ? 'izquierdo'
                : (fieldValue(card, 'soporte_der') === 'MOTOR' ? 'derecho' : '');
        }
        if (row.classList.contains('d-none')) return '';
        var mp = card.querySelector('[name="mando_position_' + idx + '"]');
        return { izquierda: 'izquierdo', derecha: 'derecho' }[mp ? mp.value : ''] || '';
    }

    function caracteristicasResumen(card, sinTelas) {
        var idx = card.getAttribute('data-idx');
        var orden = {};
        ((card._safraConfig || {}).fields || []).forEach(function (f, pos) {
            orden[f.code] = f.resumen ? [0, f.resumen, pos] : [1, 0, pos];
        });
        var filas = [];
        card.querySelectorAll('.safra-field[data-field]').forEach(function (row) {
            var code = row.getAttribute('data-field');
            // Tarea 10524: con motor, de qué lado va su mando («Motor con
            // mando izquierdo»): en una secuencia, el soporte con la pieza
            // Motor; sin secuencia, la Posición del mando elegida.
            if (orden[code] && code === 'mando_position' && hasMotorCard(card)) {
                var ladoMotor = ladoMandoMotor(card, idx, row);
                if (ladoMotor) {
                    var lblM = row.querySelector('.safra-label');
                    filas.push({ k: orden[code], label: lblM ? lblM.textContent.trim() : code,
                                 txt: 'Motor con mando ' + ladoMotor });
                    return;
                }
            }
            if (!orden[code] || RESUMEN_EN_NOMBRE[code] || (sinTelas && RESUMEN_TELAS[code]) ||
                row.classList.contains('d-none') || row.classList.contains('tela-hidden')) return;
            var el = card.querySelector('[name="' + code + '_' + idx + '"]');
            if (!el) return;
            var txt = '';
            if (el.type === 'checkbox') {
                txt = el.checked ? 'Sí' : '';
            } else if (el.tagName === 'SELECT') {
                txt = el.value ? ((el.options[el.selectedIndex] || {}).text || '') : '';
            } else if (el.type === 'hidden') {
                var dn = row.querySelector('.dp-name');
                txt = el.value ? ((dn && dn.textContent) || el.value) : '';
            } else {
                txt = el.value || '';
            }
            txt = txt.trim();
            // R-057: con «Mismo cabezal» el mando lo define la secuencia (el
            // campo queda vacío): se muestra el lado del soporte «Mando».
            if (!txt && code === 'mando_position') {
                var sIzq = fieldValue(card, 'soporte_izq'), sDer = fieldValue(card, 'soporte_der');
                txt = sIzq === 'MANDO' ? 'Izquierda' : (sDer === 'MANDO' ? 'Derecha' : '');
            }
            var lbl = row.querySelector('.safra-label');
            if (txt) filas.push({ k: orden[code], label: lbl ? lbl.textContent.trim() : code, txt: txt });
        });
        filas.sort(function (x, y) {
            for (var i = 0; i < 3; i++) if (x.k[i] !== y.k[i]) return x.k[i] - y.k[i];
            return 0;
        });
        return filas;
    }

    // Resumen de pedido (F135): todas las persianas con imagen, descripción,
    // medidas y precio antes de guardar. Barrido de la matriz (fila 124):
    // columnas y orden como el portal actual de Safra.
    // R-060: «Tela — N lamas/telos · Perfil …» de cada tela de la persiana, en
    // los sistemas con lamas por tela (Panel Japonés…). R-091: también con
    // telas combinadas (2 en 1…), y va en la columna Nombre del resumen.
    function telasDetalleHtml(card, idx) {
        var conLamas = !!card.querySelector('[name="lamas_tela_1_' + idx + '"]');
        var combinadas = [2, 3, 4, 5].some(function (n) {
            var f = card.querySelector('[name="fabric_id_' + n + '_' + idx + '"]');
            return f && f.value;
        });
        if (!conLamas && !combinadas) return '';
        var val = function (code) {
            var el = card.querySelector('[name="' + code + '_' + idx + '"]');
            if (!el) return '';
            return el.tagName === 'SELECT' ? (el.value ? ((el.options[el.selectedIndex] || {}).text || '') : '') : (el.value || '');
        };
        var perfil = val('perfil');
        var html = '', hay = false;
        for (var n = 1; n <= 5; n++) {
            var suf = n === 1 ? '' : '_' + n;
            var fab = card.querySelector('[name="fabric_id' + suf + '_' + idx + '"]');
            if (!fab || !fab.value) continue;
            var lamas = val('lamas_tela_' + n);
            if (lamas || combinadas) hay = true;
            var tela = ((fab.options[fab.selectedIndex] || {}).text || '') + ' ' + val('color_id' + suf);
            var coord = val(n === 1 ? 'coordinado' : 'coordinado_tela_' + n);
            var extra = (perfil + ' ' + coord).trim();
            var partes = [];
            if (lamas) partes.push(esc(lamas) + ' lamas/telos');
            else if (conLamas) partes.push('— lamas/telos');
            if (extra) partes.push(esc(extra));
            html += '<div class="safra-resumen-tela"><strong>' + esc(tela.trim()) + '</strong>' +
                (partes.length ? ': ' + partes.join(' · ') : '') + '</div>';
        }
        if (!hay) return '';
        // El total de lamas/telos va arriba, con su etiqueta del formulario.
        var tot = card.querySelector('[name="quantity_lamas_' + idx + '"]');
        var totRow = card.querySelector('.safra-field[data-field="quantity_lamas"]');
        var totHtml = '';
        if (tot && tot.value && totRow && !totRow.classList.contains('d-none')) {
            var lbl = totRow.querySelector('.safra-label');
            var totTxt = tot.tagName === 'SELECT' ? ((tot.options[tot.selectedIndex] || {}).text || tot.value) : tot.value;
            totHtml = '<div><strong>' + esc(lbl ? lbl.textContent.replace('*', '').trim() : 'Cantidad de lamas') +
                ':</strong> ' + esc(totTxt) + '</div>';
        }
        return '<div class="safra-resumen-telas">' + totHtml + html + '</div>';
    }

    function openSummary() {
        var overlay = document.getElementById('safra-summary-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'safra-summary-overlay';
            document.body.appendChild(overlay);
            overlay.addEventListener('click', function (e) {
                if (e.target === overlay) overlay.classList.remove('open');
            });
        }
        var rows = '';
        var hayDeSecuencia = false;
        document.querySelectorAll('#lines-container .safra-line').forEach(function (card, n) {
            var idx = card.getAttribute('data-idx');
            var get = function (code) {
                var el = card.querySelector('[name="' + code + '_' + idx + '"]');
                return el ? (el.value || '') : '';
            };
            var img = card.querySelector('.pi-img');
            var prod = card.querySelector('.pi-producto');
            var pf = card.querySelector('.pi-final');
            var price = pf ? parseFloat(pf.dataset.price || 0) : 0;
            var mech = card.querySelector('.pi-mech');
            var mechTxt = mech && !mech.classList.contains('pi-mech-pend') ? mech.textContent.trim() : '';
            var telasHtml = telasDetalleHtml(card, idx);
            var corteRes = (card._corte || {}).resumen;
            var carac = caracteristicasResumen(card, !!telasHtml).map(function (c) {
                return '<li><strong>' + esc(c.label) + '</strong>: ' + esc(c.txt) + '</li>';
            }).join('');
            // R-074: el nombre de la secuencia, primero y resaltado.
            var shEl = card.querySelector('[name="same_header_' + idx + '"]');
            var seqNombre = shEl && shEl.checked ? (get('sequence_name') || '').trim() : '';
            if (seqNombre) {
                hayDeSecuencia = true;
                carac = '<li class="safra-resumen-secuencia"><strong>Nombre secuencia</strong>: ' +
                    '<span class="safra-seq-chip">' + esc(seqNombre) + '</span></li>' + carac;
            }
            var medidas = (get('width') || get('height'))
                ? '<div><strong>Dimensiones:</strong> <span class="safra-chip">' + esc(get('width') || '—') + ' mts</span> x ' +
                  '<span class="safra-chip">' + esc(get('height') || '—') + ' mts</span></div>'
                : '';
            rows += '<tr>' +
                '<td class="s-linea"><span class="safra-resumen-num">' + (n + 1) + '</span></td>' +
                '<td class="s-nombre">' +
                    (img && img.src && !img.classList.contains('is-placeholder') ? '<img class="s-img" src="' + esc(img.src) + '" alt=""/>' : '') +
                    '<div class="fw-bold">' + esc((prod && prod.textContent.trim()) || 'Persiana sin configurar') + '</div>' +
                    medidas +
                    '<div><strong>Cantidad:</strong> <span class="safra-chip">' + esc(get('quantity') || '1') + ' und</span></div>' +
                    // Tarea 10524 (R-061): el corte de la tela, como en «Mis cotizaciones».
                    (corteRes ? '<div class="safra-resumen-corte">' + esc(corteRes[0]) + '<strong>' +
                        esc(corteRes[1]) + '</strong></div>' : '') +
                    telasHtml + '</td>' +
                '<td>' + (carac ? '<ul class="safra-resumen-campos">' + carac + '</ul>' : '') +
                    (mechTxt ? '<ul class="safra-resumen-campos safra-resumen-mecanismo"><li><strong>Mecanismo:</strong> ' +
                        esc(mechTxt) + '</li></ul>' : '') + '</td>' +
                '<td class="s-num">' + money(price) + '</td></tr>';
        });
        var total = document.getElementById('total-grand');
        overlay.innerHTML = '<div class="safra-summary-modal">' +
            '<h3>Resumen de pedido</h3>' +
            '<div class="s-tablewrap"><table>' +
            '<thead><tr><th class="s-linea">Línea</th><th>Nombre</th><th>Características</th><th class="s-num">Precio</th></tr></thead>' +
            '<tbody>' + rows + '</tbody></table></div>' +
            '<div class="s-total">Total (IVA incluido): <strong>' + (total ? total.textContent : '$ 0') + '</strong></div>' +
            '<div class="s-actions">' +
            (hayDeSecuencia ? '<button type="button" class="btn-safra-light" id="btn-summary-seq">' +
                '<i class="fa fa-link"></i> Configurar Secuencia</button>' : '') +
            '<button type="button" class="btn-safra-light" id="btn-summary-close">Seguir editando</button>' +
            '<button type="button" class="btn-safra" id="btn-summary-save">Guardar pedido</button>' +
            '</div></div>';
        overlay.classList.add('open');
        overlay.querySelector('#btn-summary-close').addEventListener('click', function () {
            overlay.classList.remove('open');
        });
        var btnSeq = overlay.querySelector('#btn-summary-seq');
        if (btnSeq) btnSeq.addEventListener('click', function () {
            overlay.classList.remove('open');
            if (window.safraAbrirSecuencia) window.safraAbrirSecuencia();
        });
        overlay.querySelector('#btn-summary-save').addEventListener('click', function () {
            overlay.classList.remove('open');
            validateAndSubmit(document.getElementById('safra-quoter-form'));
        });
    }

    // Prevalidación del pedido: corre el motor de validaciones del servidor
    // antes del submit. Los errores bloquean; las advertencias solo informan.
    // Reúne los datos del formulario y pide la validación del pedido; las
    // validaciones locales (archivo del diseño propio) van primero.
    function collectIssues(form) {
        var data = {};
        new FormData(form).forEach(function (value, key) {
            // Los archivos no viajan por jsonrpc; van en el POST multipart.
            if (value instanceof File) return;
            data[key] = value;
        });
        // Diseño elegido exige el archivo con formato de aprobación (el
        // servidor también lo bloquea; esto solo evita el viaje).
        var localIssues = [];
        form.querySelectorAll('.safra-line').forEach(function (card, pos) {
            var i = card.getAttribute('data-idx');
            var sel = card.querySelector('[name="custom_design_' + i + '"]');
            var block = card.querySelector('.safra-design-block');
            var fi = card.querySelector('[name="design_file_' + i + '"]');
            // El archivo solo es obligatorio para «Diseño propio» (OTROS).
            if (sel && sel.value === 'OTROS' && block && !block.classList.contains('d-none') &&
                fi && !(fi.files && fi.files.length) && !(card._disenoDe && card._disenoNombre)) {
                // 03-dic (COT-SAF-00271): el enlace lleva al campo del archivo.
                localIssues.push({ line: pos + 1, severity: 'error', campo: 'design_upload',
                                   message: 'Diseño propio: adjunte el archivo del diseño a imprimir (JPG, PNG o PDF).' });
            }
        });
        return rpc('/cotizador/ajax/validar', data).then(function (issues) {
            return localIssues.concat(issues || []);
        });
    }

    // Sprint 1.6: los mensajes de todo el pedido llegan con line = 0.
    function quien(issue) {
        return issue.line ? 'Persiana ' + issue.line : 'Pedido';
    }

    // Reunión 02-dic: «Persiana N» lleva a esa persiana y, si el mensaje
    // tiene campo, a ese campo.
    function quienEnlace(issue) {
        return issue.line ? enlaceCampo(quien(issue), issue.campo || '', issue.line, issue.campo ? issue.message : '')
                          : quien(issue);
    }

    // Pinta todos los errores (rojo) y advertencias (amarillo) del pedido.
    function renderIssues(form, issues) {
        var banner = document.getElementById('safra-val-banner');
        if (!banner) {
            banner = document.createElement('div');
            banner.id = 'safra-val-banner';
            form.parentNode.insertBefore(banner, form);
        }
        var errors = issues.filter(function (i) { return i.severity === 'error'; });
        var others = issues.filter(function (i) { return i.severity !== 'error'; });
        var html = '';
        if (errors.length) {
            html += '<div class="alert alert-danger"><strong>Corrija los siguientes errores:</strong><ul class="mb-0">' +
                errors.map(function (i) { return '<li>' + quienEnlace(i) + ': ' + esc(i.message) + '</li>'; }).join('') +
                '</ul></div>';
        }
        if (others.length) {
            // Acuerdo de la reunión: las advertencias no bloquean, pero
            // el cliente debe VERLAS y decidir — sin este alto el submit
            // navegaba de inmediato y el aviso desaparecía sin leerse.
            // Sprint 1.7: la información sale en azul.
            html += alertasPorSeveridad(others, function (i) { return quien(i) + ': ' + i.message; }) +
                (errors.length ? '' :
                    '<button type="button" class="btn btn-warning btn-sm mb-2" id="btn-warn-continue">' +
                    'Entiendo, enviar el pedido de todos modos</button>');
        }
        // Reunión 09-oct (fila 4): el aviso de arriba se conserva y abre de
        // nuevo la ventana con el detalle.
        if (html) {
            html += '<button type="button" class="btn btn-link btn-sm p-0 mb-2" id="btn-val-detalle">' +
                '<i class="fa fa-external-link"></i> Ver los mensajes en una ventana</button>';
        }
        banner.innerHTML = html;
        form._safraIssues = issues;
        var go = banner.querySelector('#btn-warn-continue');
        if (go) go.addEventListener('click', function () {
            // Fila 74: con persianas sin restricciones hay que aceptar en la ventana.
            if (lineasSinRestricciones(form).length || conVerificacion(form)) openIssuesModal(form, form._safraIssues || []);
            else enviarFormulario(form);
        });
        var det = banner.querySelector('#btn-val-detalle');
        if (det) det.addEventListener('click', function () { openIssuesModal(form, form._safraIssues || []); });
        return { banner: banner, total: errors.length + others.length };
    }

    // Reunión 09-oct (fila 4): al Finalizar con errores o advertencias se
    // abre una ventana con TODOS los mensajes — el aviso de arriba quedaba
    // fuera de la vista y el cliente no sabía por qué no avanzaba. Con solo
    // advertencias, la ventana ofrece enviar el pedido de todos modos.
    // Reunión 15-oct (fila 74): persianas marcadas «Pedido sin
    // restricciones» (número de persiana en el pedido).
    function lineasSinRestricciones(form) {
        var nums = [];
        form.querySelectorAll('#lines-container .safra-line').forEach(function (card, pos) {
            var idx = card.getAttribute('data-idx');
            var chk = card.querySelector('[name="sin_restricciones_' + idx + '"]');
            if (chk && chk.checked) nums.push(pos + 1);
        });
        return nums;
    }

    // Reunión 09-nov (fila 74): «Pedido sin restricciones» se unifica con
    // «Requiere verificación de fabricación» (todo el pedido): al cerrar la
    // cotización el cliente acepta que se evalúa sin garantía.
    function conVerificacion(form) {
        var chk = form && form.querySelector('[name="requiere_verificacion"]');
        return !!(chk && chk.checked);
    }

    function openIssuesModal(form, issues) {
        var overlay = document.getElementById('safra-issues-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'safra-issues-overlay';
            document.body.appendChild(overlay);
            overlay.addEventListener('click', function (e) {
                if (e.target === overlay) overlay.classList.remove('open');
            });
        }
        var errors = issues.filter(function (i) { return i.severity === 'error'; });
        var others = issues.filter(function (i) { return i.severity !== 'error'; });
        var infos = others.filter(function (i) { return i.severity === 'info'; });
        var warns = others.filter(function (i) { return i.severity !== 'info'; });
        var lista = function (items) {
            return '<ul>' + items.map(function (i) {
                return '<li><strong>' + quienEnlace(i) + ':</strong> ' + esc(i.message) + '</li>';
            }).join('') + '</ul>';
        };
        var sinR = lineasSinRestricciones(form);
        var verif = conVerificacion(form);
        overlay.innerHTML = '<div class="safra-summary-modal safra-issues-modal" role="dialog" aria-modal="true">' +
            '<h3>' + (errors.length ? 'El pedido tiene errores por corregir'
                : (others.length ? 'Revise las advertencias del pedido'
                    : (verif ? 'Verificación de fabricación' : 'Pedido sin restricciones'))) + '</h3>' +
            (errors.length ? '<div class="alert alert-danger"><strong>Errores (' + errors.length + '):</strong> no permiten enviar el pedido.' + lista(errors) + '</div>' : '') +
            (warns.length ? '<div class="alert alert-warning"><strong>Advertencias (' + warns.length + '):</strong> no bloquean, pero revíselas antes de enviar.' + lista(warns) + '</div>' : '') +
            (infos.length ? '<div class="alert alert-info"><strong>Información (' + infos.length + '):</strong>' + lista(infos) + '</div>' : '') +
            (!errors.length && sinR.length ?
                '<div class="alert alert-danger"><strong>Persianas sin restricciones: ' + sinR.join(', ') + '.</strong> ' +
                'Se fabrican sin garantía y el pedido queda pendiente de que producción apruebe que se pueden fabricar.' +
                '<label class="d-block mt-2"><input type="checkbox" id="chk-sin-garantia"/> ' +
                'He leído y acepto que estas persianas no tienen garantía.</label></div>' : '') +
            (!errors.length && verif && !sinR.length ?
                '<div class="alert alert-danger"><strong>Requiere verificación de fabricación.</strong> ' +
                'El pedido se evalúa inicialmente sin garantía: planta lo revisa y, según su análisis, ' +
                'puede quedar con garantía. Se le informará en el portal al aprobarlo.' +
                '<label class="d-block mt-2"><input type="checkbox" id="chk-sin-garantia"/> ' +
                'He leído y acepto que el pedido se evalúa sin garantía.</label></div>' : '') +
            '<div class="s-actions">' +
            '<button type="button" class="btn-safra-light" id="btn-issues-close">' + (errors.length ? 'Corregir' : 'Seguir editando') + '</button>' +
            (errors.length ? '<button type="button" class="btn-safra-light" id="btn-issues-draft"><i class="fa fa-save"></i> Guardar borrador y corregir después</button>' : '') +
            (errors.length ? '' : '<button type="button" class="btn-safra" id="btn-issues-send">Entiendo, enviar el pedido de todos modos</button>') +
            '</div></div>';
        overlay.classList.add('open');
        overlay.querySelector('#btn-issues-close').addEventListener('click', function () {
            overlay.classList.remove('open');
            var banner = document.getElementById('safra-val-banner');
            if (banner) banner.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
        var draft = overlay.querySelector('#btn-issues-draft');
        if (draft) draft.addEventListener('click', function () {
            overlay.classList.remove('open');
            guardarBorrador(form);
        });
        var send = overlay.querySelector('#btn-issues-send');
        var acepta = overlay.querySelector('#chk-sin-garantia');
        if (send && acepta) {
            send.disabled = true;
            acepta.addEventListener('change', function () { send.disabled = !acepta.checked; });
        }
        if (send) send.addEventListener('click', function () {
            if (acepta && !acepta.checked) return;
            var hid = form.querySelector('input[name="acepta_sin_garantia"]');
            if (!hid) {
                hid = document.createElement('input');
                hid.type = 'hidden';
                hid.name = 'acepta_sin_garantia';
                form.appendChild(hid);
            }
            hid.value = acepta ? '1' : '';
            overlay.classList.remove('open');
            enviarFormulario(form);
        });
    }

    // Guardar el avance
    // como borrador SIN salir del formulario (el «Guardar borrador» de abajo
    // lleva a la cotización). Lo usan el botón flotante «Guardar avance» y
    // «Guardar línea». La cotización queda guardada: si se recarga la página
    // o se cae la conexión, se retoma desde Mis cotizaciones › Editar.
    function avisoAvance(texto, malo) {
        var el = document.getElementById('safra-avance-aviso');
        if (!el) {
            el = document.createElement('div');
            el.id = 'safra-avance-aviso';
            el.setAttribute('role', 'status');
            document.body.appendChild(el);
        }
        el.textContent = texto;
        el.className = malo ? 'malo' : 'bien';
        clearTimeout(el._t);
        el._t = setTimeout(function () { el.className = ''; }, malo ? 8000 : 4000);
    }

    function guardarAvance(form) {
        if (!form) return Promise.resolve();
        // R-055 / R-059: un guardado pedido mientras otro está en camino no se
        // descarta ni corre en paralelo (podía pisarlo y dejar la persiana
        // nueva sin guardar o las líneas en otro orden): se hace al terminar
        // el anterior, con lo que haya en pantalla en ese momento.
        if (form._guardandoAvance) {
            form._avancePendiente = true;
            return form._avancePromesa || Promise.resolve();
        }
        form._guardandoAvance = true;
        var boton = document.getElementById('btn-guardar-avance');
        if (boton) boton.disabled = true;
        sincronizarGuardadas(form);
        var datos = new FormData(form);
        datos.set('guardar_borrador', '1');
        datos.set('quedarse', '1');
        form._avancePromesa = fetch(form.getAttribute('action'), { method: 'POST', body: datos, credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (!res || !res.ok) {
                    avisoAvance((res && res.mensaje) || 'No se pudo guardar el avance.', true);
                    return;
                }
                var hid = form.querySelector('input[name="quote_id"]');
                if (!hid) {
                    hid = document.createElement('input');
                    hid.type = 'hidden';
                    hid.name = 'quote_id';
                    form.appendChild(hid);
                }
                hid.value = res.quote_id;
                // Las persianas quedan guardadas: su línea y su diseño propio.
                Object.keys(res.persianas || {}).forEach(function (idx) {
                    var card = form.querySelector('.safra-line[data-idx="' + idx + '"]');
                    if (!card) return;
                    var p = res.persianas[idx];
                    card._guardada = p.linea;
                    card._disenoDe = p.linea;
                    card._disenoNombre = p.diseno || '';
                    var fi = card.querySelector('[name="design_file_' + idx + '"]');
                    if (fi && p.diseno) fi.value = '';
                    marcarDisenoGuardado(card);
                });
                avisoAvance('Avance guardado en ' + res.nombre + '. Si sale de la página, lo retoma en Mis cotizaciones › Editar.', false);
            })
            .catch(function () {
                avisoAvance('No se pudo guardar el avance: revise la conexión e intente de nuevo.', true);
            })
            .then(function () {
                form._guardandoAvance = false;
                if (boton) boton.disabled = false;
                if (form._avancePendiente) {
                    form._avancePendiente = false;
                    return guardarAvance(form);
                }
            });
        return form._avancePromesa;
    }

    function botonGuardarAvance(form) {
        if (!form || document.getElementById('btn-guardar-avance')) return;
        var b = document.createElement('button');
        b.type = 'button';
        b.id = 'btn-guardar-avance';
        b.className = 'btn-safra';
        b.title = 'Guarda lo que lleva como borrador, sin salir del formulario';
        b.innerHTML = '<i class="fa fa-floppy-o"></i> Guardar avance';
        b.addEventListener('click', function () { guardarAvance(form); });
        document.body.appendChild(b);
    }

    // Revisión 27-oct (pruebas de Safra): guardar el pedido sin finalizar,
    // aunque tenga errores. Las persianas sin referencia y color no se
    // pueden guardar: se avisa antes.
    function guardarBorrador(form) {
        var faltan = [];
        form.querySelectorAll('#lines-container .safra-line').forEach(function (card, pos) {
            var idx = card.getAttribute('data-idx');
            var f = card.querySelector('[name="fabric_id_' + idx + '"]');
            var c = card.querySelector('[name="color_id_' + idx + '"]');
            // 24-nov (hallazgos R-003/R-005): los sistemas sin tela (rieles
            // armados, motores ensamblados) se guardan sin referencia.
            if (sinTela(card)) return;
            if (!(f && f.value && c && c.value)) faltan.push(pos + 1);
        });
        if (faltan.length && !window.confirm('Las persianas ' + faltan.join(', ') +
                ' no tienen referencia y color, y no se guardan en el borrador. ¿Guardar de todos modos?')) {
            return;
        }
        var hid = form.querySelector('input[name="guardar_borrador"]');
        if (!hid) {
            hid = document.createElement('input');
            hid.type = 'hidden';
            hid.name = 'guardar_borrador';
            form.appendChild(hid);
        }
        hid.value = '1';
        enviarFormulario(form);
    }

    // Safra (14-dic): de qué persiana guardada viene cada tarjeta
    // («linea_guardada_N»), para que el historial de la cotización diga qué
    // cambió en cada una (y no las compare por su posición).
    function sincronizarGuardadas(form) {
        form.querySelectorAll('input.safra-linea-guardada').forEach(function (el) { el.remove(); });
        form.querySelectorAll('.safra-line[data-idx]').forEach(function (card) {
            if (!card._guardada) return;
            var hid = document.createElement('input');
            hid.type = 'hidden';
            hid.className = 'safra-linea-guardada';
            hid.name = 'linea_guardada_' + card.getAttribute('data-idx');
            hid.value = card._guardada;
            form.appendChild(hid);
        });
    }

    function enviarFormulario(form) {
        sincronizarGuardadas(form);
        form.submit();
    }

    function validateAndSubmit(form) {
        limpiarMarcasCampo(form);
        // Si se está guardando el avance, se espera: finalizar antes de que
        // termine creaba otra cotización o pisaba las líneas (R-055 / R-059).
        var espera = form._avancePromesa || Promise.resolve();
        espera.then(function () { return collectIssues(form); }).then(function (issues) {
            var r = renderIssues(form, issues);
            if (r.total || lineasSinRestricciones(form).length || conVerificacion(form)) {
                // Desde este intento el aviso se mantiene al día solo.
                form._safraLiveVal = true;
                openIssuesModal(form, issues);
                return;
            }
            form._safraLiveVal = false;
            enviarFormulario(form);
        }).catch(function () {
            // Si la prevalidación falla, el respaldo del servidor decide.
            enviarFormulario(form);
        });
    }

    // Reunión 28-sep (fila 13): tras un «Finalizar» con errores, cada
    // cambio del cliente vuelve a validar el pedido (con una pausa para no
    // consultar al servidor en cada tecla) y el aviso se actualiza: lo
    // corregido desaparece sin tener que pulsar Finalizar otra vez.
    var liveValTimer = null;
    function revalidarEnLinea(form) {
        if (!form._safraLiveVal) return;
        clearTimeout(liveValTimer);
        liveValTimer = setTimeout(function () {
            collectIssues(form).then(function (issues) {
                if (!renderIssues(form, issues).total) {
                    form._safraLiveVal = false;
                    var ov = document.getElementById('safra-issues-overlay');
                    if (ov) ov.classList.remove('open');
                }
            }).catch(function () {});
        }, 800);
    }

    function init() {
        var form = document.getElementById('safra-quoter-form');
        if (!form) return;
        systems = parseJSON('safra-systems-data', []);
        defaultConfig = parseJSON('safra-default-config', { fields: [] });
        defaultSystemId = form.getAttribute('data-default-system') || 0;
        var btnAdd = document.getElementById('btn-add-line');
        if (btnAdd) btnAdd.addEventListener('click', function () { addLine(); });
        var btnSummary = document.getElementById('btn-summary');
        if (btnSummary) btnSummary.addEventListener('click', openSummary);
        var btnBorrador = document.getElementById('btn-borrador');
        if (btnBorrador) btnBorrador.addEventListener('click', function () { guardarBorrador(form); });
        // Guardar el avance sin salir.
        botonGuardarAvance(form);
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            validateAndSubmit(form);
        });
        // 4-nov: un obligatorio vacío en una persiana colapsada no se puede
        // mostrar y el navegador no avisa; se abre la persiana para que se vea.
        form.addEventListener('invalid', function (e) {
            var card = e.target.closest && e.target.closest('.safra-line.collapsed');
            if (card) card.classList.remove('collapsed');
        }, true);
        ['input', 'change', 'safra:toggle'].forEach(function (ev) {
            form.addEventListener(ev, function () { revalidarEnLinea(form); });
        });
        ensureDatalists();
        // Revisión 17-sep: la rueda del mouse sobre un campo numérico
        // cambiaba medidas sin querer — al detectar la rueda se quita el
        // foco y el scroll sigue normal.
        // 24-nov (hallazgo R-001, reincidencia): en algunos navegadores el
        // número alcanzaba a cambiar antes de perder el foco. Ahora la rueda
        // sobre un campo numérico nunca cambia su valor: se cancela, el campo
        // pierde el foco y la página se desplaza igual.
        document.addEventListener('wheel', function (e) {
            var t = e.target;
            if (!t || t.tagName !== 'INPUT' || t.type !== 'number') return;
            if (document.activeElement === t) {
                e.preventDefault();
                var factor = e.deltaMode === 1 ? 16 : (e.deltaMode === 2 ? window.innerHeight : 1);
                window.scrollBy(e.deltaX * factor, e.deltaY * factor);
            }
            t.blur();
        }, { passive: false, capture: true });
        bindPedido(form);
        var edit = parseJSON('safra-edit-data', null);
        if (edit && edit.lineas && edit.lineas.length) loadEdit(form, edit);
        else addLine();
    }

    // Sprint 1.6 (filas 126-128): lo que se marca para todo el pedido.
    function bindPedido(form) {
        // Reunión 13-nov: al elegir o cambiar el cliente, los precios se
        // recalculan con sus descuentos.
        // Tarea 13416 (punto 6): Alineado, la localización o el motor de una
        // persiana cambian el precio del motor de las que van después.
        form.addEventListener('change', function (e) {
            var n = (e.target && e.target.name) || '';
            if (!/^(aligned|same_header|location|has_motor|motor)_\d+$/.test(n)) return;
            var card = e.target.closest('.safra-line');
            var despues = false;
            document.querySelectorAll('#lines-container .safra-line').forEach(function (c) {
                if (despues) fetchPriceSoon(c);
                if (c === card) despues = true;
            });
        });
        document.addEventListener('safra:cliente', function () {
            document.querySelectorAll('#lines-container .safra-line').forEach(function (c) { fetchPrice(c); });
        });
        var express = form.querySelector('[name="safra_express"]');
        if (express) express.addEventListener('change', function () {
            document.querySelectorAll('#lines-container .safra-line').forEach(function (c) { fetchPrice(c); });
        });
        var exp = form.querySelector('[name="es_exportacion"]');
        if (exp) exp.addEventListener('change', updateTotal);
        var verif = form.querySelector('[name="requiere_verificacion"]');
        var obs = form.querySelector('[name="verificacion_observaciones"]');
        if (verif && obs) {
            // Las observaciones las exige el cotizador al finalizar (con su
            // mensaje), no el navegador.
            var sync = function () {
                obs.classList.toggle('d-none', !verif.checked);
                document.querySelectorAll('#lines-container .safra-line').forEach(syncFlowLock);
            };
            verif.addEventListener('change', sync);
            sync();
        }
    }

    // Reunión 09-nov (fila 2): al editar, cada persiana avisa qué de lo que
    // eligió el cliente ya no está disponible (cualquier ítem inactivado),
    // para que lo cambie; el portal no lo reemplaza sin decirle.
    function avisarNoDisponibles(card, motivos) {
        if (!motivos || !motivos.length) return;
        var box = document.createElement('div');
        box.className = 'alert alert-warning safra-no-disponibles';
        box.innerHTML = '<strong><i class="fa fa-exclamation-triangle"></i> Algunos ítems que eligió ya no están disponibles.</strong> ' +
            'Cámbielos para poder finalizar el pedido:<ul class="mb-0">' +
            motivos.map(function (m) { return '<li>' + esc(m) + '</li>'; }).join('') + '</ul>';
        var body = card.querySelector('.line-body');
        if (body) body.insertBefore(box, body.firstChild);
        else card.appendChild(box);
    }

    // Reunión 09-nov (fila 2): cada ítem que ya no está disponible queda
    // elegido en gris («ya no disponible»; una opción deshabilitada no se
    // envía, así que hay que elegir otra para finalizar) y el aviso sale
    // debajo de su campo. Lo que no tiene campo en el formulario se avisa
    // arriba de la persiana.
    function marcarNoDisponibles(card) {
        var items = card._noDisp || [];
        if (!items.length) return;
        var idx = card.getAttribute('data-idx');
        var sueltos = [];
        items.forEach(function (it) {
            var el = it.code && card.querySelector('[name="' + it.code + '_' + idx + '"]');
            var wrap = el && el.closest('.safra-field');
            if (!el || !wrap) {
                sueltos.push(it.motivo);
                return;
            }
            if (el.tagName === 'SELECT' && it.valor) {
                var opt = null;
                for (var i = 0; i < el.options.length; i++) {
                    if (el.options[i].value === it.valor) opt = el.options[i];
                }
                if (!opt) {
                    opt = document.createElement('option');
                    opt.value = it.valor;
                    el.appendChild(opt);
                }
                opt.textContent = (it.nombre || opt.textContent) + ' (no disponible)';
                opt.disabled = true;
                opt.className = 'safra-opt-nodisp';
                el.value = it.valor;
                el.classList.add('safra-sel-nodisp');
            }
            var aviso = document.createElement('div');
            aviso.className = 'safra-aviso-nodisp';
            var motivo = it.nombre ? '«' + it.nombre + '» ya no está disponible'
                : it.motivo.charAt(0).toUpperCase() + it.motivo.slice(1);
            aviso.innerHTML = '<i class="fa fa-exclamation-triangle"></i> ' + esc(motivo) +
                ': elija otra opción para poder finalizar el pedido.';
            (wrap.querySelector('.safra-control') || wrap).appendChild(aviso);
            var limpiar = function () {
                if (el.value === it.valor) return;
                aviso.remove();
                el.classList.remove('safra-sel-nodisp');
                el.removeEventListener('change', limpiar);
            };
            el.addEventListener('change', limpiar);
        });
        if (sueltos.length) avisarNoDisponibles(card, sueltos);
    }

    // Sprint 1.6 (fila 123): editar una cotización guardada — cada persiana
    // se arma como un duplicado, con los valores guardados.
    function loadEdit(form, edit) {
        // Ajustes Sprint 1.6 (26-oct): también proyectos especiales,
        // verificación (rechazada, se corrige y se reenvía), embalaje y
        // orden de compra.
        ['safra_express', 'es_exportacion', 'es_proyecto_especial', 'requiere_verificacion'].forEach(function (code) {
            var chk = form.querySelector('[name="' + code + '"]');
            if (chk) {
                chk.checked = !!edit[code];
                chk.dispatchEvent(new Event('change'));
            }
        });
        var obs = form.querySelector('[name="verificacion_observaciones"]');
        if (obs) obs.value = edit.verificacion_observaciones || '';
        var orden = form.querySelector('[name="orden_compra"]');
        if (orden) orden.value = edit.orden_compra || '';
        var clienteFinal = form.querySelector('[name="cliente_final"]');
        if (clienteFinal) clienteFinal.value = edit.cliente_final || '';
        // Datos de despacho (filas 184-188).
        // Odoo carga el paquete con «defer»: este archivo puede arrancar antes
        // que safra_despacho.js; entonces el dato queda pendiente y ese
        // archivo lo carga al iniciar (4-nov: el borrador no conservaba el
        // despacho al editar).
        if (edit.despacho && edit.despacho.country_id !== undefined) {
            if (window.safraDespachoCargar) window.safraDespachoCargar(edit.despacho);
            else window.safraDespachoPendiente = edit.despacho;
        }
        // Safra (17-dic, despacho 1.4 y 1.5): una sola opción de embalaje y el
        // destino de fabricación (maquila).
        var embalaje = form.querySelector('[name="embalaje"]');
        if (embalaje) {
            embalaje.value = String((edit.embalaje_ids || [])[0] || '');
            if (embalaje.value !== String((edit.embalaje_ids || [])[0] || '')) embalaje.value = '';
        }
        ['destino_fabricacion_id', 'maquila_tela', 'maquila_perfileria', 'maquila_accesorios'].forEach(function (code) {
            var el = form.querySelector('[name="' + code + '"]');
            if (el && edit[code] !== undefined) {
                el.value = edit[code] ? String(edit[code]) : '';
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }
        });
        // Fila 124: «Duplicar» del resumen agrega la copia al final.
        var lineas = edit.lineas.slice();
        if (edit.duplicar > 0 && edit.duplicar <= lineas.length) {
            var copia = Object.assign({}, lineas[edit.duplicar - 1]);
            delete copia.control_channel;  // el canal es único por persiana
            // La copia entra a la secuencia sin soportes: se configura otra vez.
            delete copia.soporte_izq;
            delete copia.soporte_der;
            lineas.push(copia);
        }
        var noDisp = edit.no_disponibles || [];
        var jobs = lineas.map(function (values, pos) {
            var card = addLine();
            if (!card) return Promise.resolve();
            card._noDisp = noDisp[pos] || [];
            // 20-nov (Safra): la persiana guardada de la que viene (la copia
            // de «Duplicar» es nueva).
            card._guardada = (edit.guardadas || [])[pos] || null;
            // El diseño propio que ya tiene la persiana
            // (o la original, en la copia de «Duplicar») se conserva.
            var origen = pos < (edit.guardadas || []).length ? pos : edit.duplicar - 1;
            card._disenoDe = (edit.guardadas || [])[origen] || null;
            card._disenoNombre = (edit.disenos || [])[origen] || '';
            if (!values.system_id) {
                avisarNoDisponibles(card, card._noDisp.map(function (it) { return it.motivo; }));
                return Promise.resolve();
            }
            values = Object.assign({}, values);
            var idx = card.getAttribute('data-idx');
            card._pendingControl = values.control || null;
            card._pendingChannel = values.control_channel || null;
            delete values.control_channel;
            var sel = card.querySelector('.sel-system');
            if (sel) sel.value = values.system_id;
            return rpc('/cotizador/ajax/config', { system_id: values.system_id }).then(function (config) {
                renderBody(card, config || { fields: [] });
                return applyValues(card, idx, values).then(function () { marcarDisenoGuardado(card); });
            });
        });
        Promise.all(jobs).then(function () {
            // El canal se elige cuando el control ya cargó sus canales.
            setTimeout(function () {
                document.querySelectorAll('#lines-container .safra-line').forEach(function (c) {
                    var chan = c._pendingChannel &&
                        c.querySelector('[name="control_channel_' + c.getAttribute('data-idx') + '"]');
                    if (chan) chan.value = c._pendingChannel;
                    c._pendingChannel = null;
                });
                syncAllChannels();
                // R-056: con el servidor lento algunas opciones se vuelven a
                // armar después de cargar los valores; las que se eligen por
                // imagen (Perfil…) se repintan con lo guardado al terminar.
                document.querySelectorAll('#lines-container .safra-line').forEach(sincronizarImagenes);
                // Reunión 09-nov (fila 2): lo que ya no está disponible queda
                // elegido en gris, con el aviso junto a su campo.
                document.querySelectorAll('#lines-container .safra-line').forEach(marcarNoDisponibles);
                var cards = document.querySelectorAll('#lines-container .safra-line');
                // Fila 123: «Editar» de una persiana del resumen abre esa.
                var abrir = edit.duplicar > 0 ? cards.length - 1 :
                    (edit.linea > 0 && edit.linea <= cards.length ? edit.linea - 1 : 0);
                cards.forEach(function (c, n) { c.classList.toggle('collapsed', n !== abrir); });
                if (abrir) cards[abrir].scrollIntoView({ behavior: 'smooth', block: 'start' });
                updateTotal();
                // R-074: «Configurar Secuencia» del resumen abre el configurador.
                if (edit.secuencia && window.safraAbrirSecuencia) window.safraAbrirSecuencia();
            }, 1500);
        });
    }

    // El configurador de secuencia (safra_secuencia.js) refresca el
    // encabezado de las persianas después de asignar los soportes.
    window.safraUpdateSummary = updateSummary;
    // Revisión 03-nov (prueba T.6): el configurador de secuencia avisa al
    // aplicar los soportes para recalcular la Unificación Mando del tramo.
    window.safraSyncUnificacion = syncUnificacionSecuencias;
    window.safraFetchPriceSoon = fetchPriceSoon;
    // 03-dic: y para mostrar en Posición del mando el lado que quedó.
    window.safraSyncSameHeader = function (card) { syncSameHeader(card, card.getAttribute('data-idx')); };
    // Bloque 3: el modal de secuencia amplía la imagen del plano con el
    // mismo lightbox del cotizador.
    window.safraOpenLightbox = openLightbox;
    window.safraSegmentoExtras = segmentoExtrasPara;

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
}());
