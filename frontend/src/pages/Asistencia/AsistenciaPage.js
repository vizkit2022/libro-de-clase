import React, { useState, useEffect, useCallback, useRef } from 'react';
import axios from 'axios';
import { useAuth } from '../../context/AuthContext';
import { msgError } from '../../components/UI/Modal';
import { Icono } from '../../components/Layout/iconos';
import '../../components/UI/ui.css';
import './Asistencia.css';

const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
  'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];
const INICIAL = ['D', 'L', 'M', 'X', 'J', 'V', 'S'];

const iso = (y, m, d) => `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;

/**
 * Tipo de cada celda:
 *  - 'finde'  sábado o domingo (no se registra)
 *  - 'fuera'  antes de la matrícula o después del retiro
 *  - 'futuro' día que aún no llega
 *  - 'P' | 'A' | '' marca guardada o vacío
 */
function tipoCelda(alumno, fecha, dow, hoy) {
  if (dow === 0 || dow === 6) return 'finde';
  if ((alumno.desde && fecha < alumno.desde) || (alumno.hasta && fecha > alumno.hasta)) return 'fuera';
  if (fecha > hoy) return 'futuro';
  return null;
}

function Marca({ tipo }) {
  switch (tipo) {
    case 'P': return <span className="as-m as-p" aria-label="Presente"><Icono nombre="check" tam={15} /></span>;
    case 'A': return <span className="as-m as-a" aria-label="Ausente"><Icono nombre="cruz" tam={14} /></span>;
    case 'finde': return <span className="as-m as-finde" aria-label="Sin clases"><Icono nombre="cruz" tam={11} /></span>;
    case 'fuera': return <span className="as-m as-fuera" aria-label="No matriculado">–</span>;
    default: return <span className="as-m as-vacio" />;
  }
}

export default function AsistenciaPage() {
  const { anio } = useAuth();
  const year = anio || new Date().getFullYear();
  const [cursos, setCursos] = useState(null);
  const [cursoId, setCursoId] = useState('');
  const [mes, setMes] = useState(new Date().getMonth() + 1);
  const [datos, setDatos] = useState(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState('');
  const [estado, setEstado] = useState('');      // '', 'guardando', 'guardado', 'error'
  const [diaHover, setDiaHover] = useState(null);
  const pendientes = useRef(0);

  useEffect(() => {
    axios.get(`/api/asistencia/cursos?year=${year}`)
      .then(r => {
        setCursos(r.data);
        setCursoId(prev => (r.data.some(c => String(c.id) === String(prev)) ? prev : (r.data[0]?.id ?? '')));
      })
      .catch(e => setError(msgError(e, 'No se pudieron cargar los cursos')));
  }, [year]);

  useEffect(() => {
    if (!cursoId) { setDatos(null); return; }
    setCargando(true); setError('');
    axios.get(`/api/asistencia/cursos/${cursoId}?mes=${mes}`)
      .then(r => setDatos(r.data))
      .catch(e => { setDatos(null); setError(msgError(e, 'No se pudo cargar la asistencia')); })
      .finally(() => setCargando(false));
  }, [cursoId, mes]);

  // Aplica marcas en pantalla al tiro y las guarda en segundo plano.
  const aplicar = useCallback(async (cambios) => {
    if (!cambios.length || !datos) return;
    const antes = datos;
    const poner = (alumnos) => alumnos.map(a => {
      const mios = cambios.filter(c => c.student_id === a.id);
      if (!mios.length) return a;
      const marcas = { ...a.marcas };
      mios.forEach(c => {
        const d = String(Number(c.fecha.slice(8)));
        if (c.estado) marcas[d] = c.estado; else delete marcas[d];
      });
      return { ...a, marcas };
    });
    setDatos(d => ({ ...d, alumnos: poner(d.alumnos) }));
    pendientes.current += 1;
    setEstado('guardando');
    try {
      await axios.put(`/api/asistencia/cursos/${datos.curso.id}`, { marcas: cambios });
      pendientes.current -= 1;
      if (!pendientes.current) setEstado('guardado');
    } catch (e) {
      pendientes.current -= 1;
      setDatos(antes);
      setEstado('error');
      setError(msgError(e, 'No se pudo guardar la asistencia'));
    }
  }, [datos]);

  if (!cursos?.length) {
    return (
      <div className="as">
        <Cabecera />
        {error ? <div className="ui-aviso ui-aviso-peligro">{error}</div>
          : <p className="ui-vacio">{cursos ? `No tienes cursos para ${year}.` : 'Cargando cursos…'}</p>}
      </div>
    );
  }

  const hoy = datos?.hoy || '';
  const dias = datos ? Array.from({ length: datos.dias }, (_, i) => {
    const d = i + 1;
    const fecha = iso(datos.curso.year, datos.mes, d);
    return { d, fecha, dow: new Date(datos.curso.year, datos.mes - 1, d).getDay() };
  }) : [];

  const clickCelda = (a, dia, actual) => {
    const nuevo = actual === 'A' ? 'P' : 'A';
    setError('');
    aplicar([{ student_id: a.id, fecha: dia.fecha, estado: nuevo }]);
  };

  // Marca como presentes a todos los que aún no tienen marca ese día.
  const todosPresentes = (dia) => {
    const cambios = datos.alumnos
      .filter(a => !tipoCelda(a, dia.fecha, dia.dow, hoy) && !a.marcas[String(dia.d)])
      .map(a => ({ student_id: a.id, fecha: dia.fecha, estado: 'P' }));
    setError('');
    aplicar(cambios);
  };

  const diaHabil = (dia) => dia.dow !== 0 && dia.dow !== 6 && dia.fecha <= hoy;

  return (
    <div className="as">
      <Cabecera estado={estado} />

      <div className="as-filtros">
        <label>
          <span>Mes</span>
          <select value={mes} onChange={e => setMes(Number(e.target.value))}>
            {MESES.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
          </select>
        </label>
        <label>
          <span>Curso</span>
          <select value={cursoId} onChange={e => setCursoId(e.target.value)}>
            {cursos.map(c => <option key={c.id} value={c.id}>{c.nombre}</option>)}
          </select>
        </label>
        <div className="as-leyenda">
          <span><Marca tipo="P" /> Presente</span>
          <span><Marca tipo="A" /> Ausente</span>
          <span><Marca tipo="finde" /> Sin clases</span>
          <span><Marca tipo="fuera" /> No matriculado</span>
        </div>
      </div>

      <p className="as-ayuda">
        Pasa el mouse sobre un día y haz click en su encabezado para dejar a todos presentes.
        Click en una casilla la cambia entre presente y ausente. Se guarda solo.
      </p>

      {error && <div className="ui-aviso ui-aviso-peligro">{error}</div>}
      {cargando && !datos && <p className="ui-vacio">Cargando…</p>}
      {datos && !datos.alumnos.length && <p className="ui-vacio">Este curso no tiene alumnos.</p>}

      {datos && datos.alumnos.length > 0 && (
        <div className={`as-tabla-wrap${cargando ? ' as-cargando' : ''}`}>
          <table className="as-tabla" onMouseLeave={() => setDiaHover(null)}>
            <thead>
              <tr>
                <th className="as-n">N°</th>
                <th className="as-nombre">Nombre</th>
                {dias.map(dia => {
                  const habil = diaHabil(dia);
                  return (
                    <th key={dia.d}
                        className={`as-dia${dia.dow === 0 || dia.dow === 6 ? ' finde' : ''}${diaHover === dia.d ? ' hover' : ''}${habil ? ' habil' : ''}${dia.fecha === hoy ? ' hoy' : ''}`}
                        onMouseEnter={() => setDiaHover(dia.d)}
                        onClick={habil ? () => todosPresentes(dia) : undefined}
                        title={habil ? 'Marcar a todos presentes' : undefined}>
                      <span>{INICIAL[dia.dow]}</span>
                      <b>{String(dia.d).padStart(2, '0')}</b>
                      {habil && diaHover === dia.d && <i className="as-todos"><Icono nombre="check" tam={11} /></i>}
                    </th>
                  );
                })}
                <th className="as-total" title="Días asistidos">A</th>
                <th className="as-total" title="Porcentaje de asistencia del mes">%</th>
              </tr>
            </thead>
            <tbody>
              {datos.alumnos.map((a, i) => {
                const presentes = Object.values(a.marcas).filter(v => v === 'P').length;
                const registrados = Object.values(a.marcas).length;
                return (
                  <tr key={a.id} className={a.estado !== 'activo' ? 'retirado' : ''}>
                    <td className="as-n">{i + 1}</td>
                    <td className="as-nombre">{a.apellido}, {a.nombre}</td>
                    {dias.map(dia => {
                      const bloqueo = tipoCelda(a, dia.fecha, dia.dow, hoy);
                      const marca = a.marcas[String(dia.d)] || '';
                      return (
                        <td key={dia.d}
                            className={`as-celda${diaHover === dia.d ? ' hover' : ''}${bloqueo ? ' bloq' : ''}`}
                            onMouseEnter={() => setDiaHover(dia.d)}
                            onClick={bloqueo ? undefined : () => clickCelda(a, dia, marca)}>
                          <Marca tipo={bloqueo === 'futuro' ? '' : (bloqueo || marca)} />
                        </td>
                      );
                    })}
                    <td className="as-total">{presentes}</td>
                    <td className="as-total">{registrados ? Math.round((presentes * 100) / registrados) : '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Cabecera({ estado }) {
  return (
    <div className="as-cab">
      <div>
        <h2>Asistencia mensual</h2>
        <p>Elige el curso y el mes para pasar lista.</p>
      </div>
      {estado && (
        <span className={`as-estado ${estado}`}>
          {estado === 'guardando' && 'Guardando…'}
          {estado === 'guardado' && <><Icono nombre="check" tam={13} /> Guardado</>}
          {estado === 'error' && 'No se guardó'}
        </span>
      )}
    </div>
  );
}
