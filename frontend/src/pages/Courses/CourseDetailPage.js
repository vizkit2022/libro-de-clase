import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import axios from 'axios';
import { useAuth } from '../../context/AuthContext';
import { buildCurriculumUrl } from '../../utils/curriculumMapping';
import UserAvatar, { avatarColor } from '../../components/UserAvatar/UserAvatar';

function getSubjectEmoji(name) {
  if (!name) return '📖';
  const lower = name.toLowerCase();
  if (lower.includes('matem')) return '🔢';
  if (lower.includes('lenguaje') || lower.includes('comunicac')) return '📝';
  if (lower.includes('historia') || lower.includes('geograf')) return '🌍';
  if (lower.includes('ciencias')) return '🔬';
  if (lower.includes('ingl')) return '🇬🇧';
  if (lower.includes('fís') || lower.includes('fis') || lower.includes('educación f')) return '⚽';
  if (lower.includes('artes vis')) return '🎨';
  if (lower.includes('música') || lower.includes('musica')) return '🎵';
  if (lower.includes('tecnol')) return '💻';
  if (lower.includes('orient')) return '🧭';
  return '📚';
}

export default function CourseDetailPage() {
  const { id } = useParams();
  const { school, user } = useAuth();
  const primary = '#2B1B14'; // color del sistema recreo.edu, igual para todos los colegios
  const [course, setCourse] = useState(null);
  const [tab, setTab] = useState('students');
  const [allStudents, setAllStudents] = useState([]);
  const [allSubjects, setAllSubjects] = useState([]);
  const [allTeachers, setAllTeachers] = useState([]);
  const [toast, setToast] = useState(null);
  const [showEnroll, setShowEnroll] = useState(false);
  const [showAddSubject, setShowAddSubject] = useState(false);
  const [enrollStudent, setEnrollStudent] = useState('');
  const [subjectForm, setSubjectForm] = useState({ subject_id:'', teacher_id:'', hours_per_week:2 });
  const [editandoJefe, setEditandoJefe] = useState(false);
  const [guardandoJefe, setGuardandoJefe] = useState(false);

  // Vuelve a leer el curso: lo usan todas las acciones que lo modifican
  const recargarCurso = async () => {
    const { data } = await axios.get(`/api/courses/${id}`);
    setCourse(data);
  };

  const definirJefe = async (teacherId) => {
    setGuardandoJefe(true);
    try {
      await axios.put(`/api/courses/${id}`, { head_teacher_id: teacherId || null });
      await recargarCurso();
      setEditandoJefe(false);
      setToast({ msg: teacherId ? 'Profesor jefe actualizado' : 'Se quitó el profesor jefe',
                 type: 'success' });
    } catch (e) {
      setToast({ msg: e.response?.data?.error || 'No se pudo guardar', type: 'error' });
    }
    setGuardandoJefe(false);
    setTimeout(() => setToast(null), 3000);
  };

  const cambiarAsignatura = async (csId, campo, valor) => {
    try {
      await axios.put(`/api/courses/${id}/subjects/${csId}`, { [campo]: valor });
      await recargarCurso();
    } catch (e) {
      setToast({ msg: e.response?.data?.error || 'No se pudo guardar', type: 'error' });
      setTimeout(() => setToast(null), 3000);
    }
  };

  const quitarAsignatura = async (cs) => {
    if (!window.confirm(
      `¿Quitar ${cs.subject?.name} de ${course.name}?\n\n` +
      `La asignatura sigue existiendo en el colegio: solo deja de dictarse en este curso.`
    )) return;
    try {
      await axios.delete(`/api/courses/${id}/subjects/${cs.id}`);
      await recargarCurso();
      setToast({ msg: 'Asignatura quitada del curso', type: 'success' });
    } catch (e) {
      setToast({ msg: e.response?.data?.error || 'No se pudo quitar', type: 'error' });
    }
    setTimeout(() => setToast(null), 3000);
  };
  const canEdit = ['admin','directivo'].includes(user?.role);

  const showToast = (msg, type='success') => { setToast({msg,type}); setTimeout(()=>setToast(null),3000); };

  useEffect(() => {
    const fetch = async () => {
      const [courseRes, studRes, subRes, teachRes] = await Promise.all([
        axios.get(`/api/courses/${id}`),
        axios.get('/api/users/?role=alumno'),
        axios.get('/api/subjects/'),
        axios.get('/api/users/?role=docentes'),
      ]);
      setCourse(courseRes.data);
      setAllStudents(studRes.data);
      setAllSubjects(subRes.data);
      setAllTeachers(teachRes.data);
    };
    fetch();
  }, [id]);

  const handleEnroll = async () => {
    if (!enrollStudent) return;
    await axios.post(`/api/courses/${id}/enroll`, { student_id: parseInt(enrollStudent), year: course.year });
    showToast('Alumno matriculado');
    const { data } = await axios.get(`/api/courses/${id}`);
    setCourse(data);
    setShowEnroll(false);
    setEnrollStudent('');
  };

  const handleAddSubject = async () => {
    if (!subjectForm.subject_id) return;
    await axios.post(`/api/courses/${id}/subjects`, subjectForm);
    showToast('Asignatura agregada');
    const { data } = await axios.get(`/api/courses/${id}`);
    setCourse(data);
    setShowAddSubject(false);
  };

  if (!course) return <div className="loading-container"><div className="spinner" /></div>;

  const enrolledIds = course.students?.map(e => e.student_id) || [];
  const unenrolled = allStudents.filter(s => !enrolledIds.includes(s.id));

  return (
    <div>
      {/* Header */}
      <div style={{ marginBottom: 24 }}>
        <Link to="/courses" style={{ color: primary, textDecoration: 'none', fontSize: 14, fontWeight: 600 }}>← Volver a cursos</Link>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginTop: 12 }}>
          <div>
            <h1 className="page-title">{course.name}</h1>
            <div className="page-subtitle" style={{ display: 'flex', alignItems: 'center',
              gap: 14, flexWrap: 'wrap' }}>
              {/* Profesor jefe, editable en el mismo lugar donde se lee */}
              {editandoJefe ? (
                <span style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  <select autoFocus disabled={guardandoJefe}
                    defaultValue={course.head_teacher_id || ''}
                    onChange={e => definirJefe(e.target.value ? parseInt(e.target.value) : null)}
                    style={{ padding: '5px 9px', border: `1px solid ${primary}`, borderRadius: 7,
                      fontSize: 13, fontFamily: 'inherit' }}>
                    <option value="">Sin profesor jefe</option>
                    {allTeachers.map(t => (
                      <option key={t.id} value={t.id}>{t.first_name} {t.last_name}{t.role === 'admin' ? ' (Administrador)' : t.role === 'directivo' ? ' (Directivo)' : ''}</option>
                    ))}
                  </select>
                  <button onClick={() => setEditandoJefe(false)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer',
                      color: '#9C8A7E', fontSize: 16 }}>×</button>
                </span>
              ) : (
                <button onClick={() => canEdit && setEditandoJefe(true)}
                  title={canEdit ? 'Definir profesor jefe' : ''}
                  style={{ background: 'none', border: 'none', padding: 0,
                    font: 'inherit', color: 'inherit', display: 'flex', alignItems: 'center',
                    gap: 6, cursor: canEdit ? 'pointer' : 'default' }}>
                  {course.head_teacher
                    ? `Prof. jefe: ${course.head_teacher.first_name} ${course.head_teacher.last_name}`
                    : <span style={{ color: '#7A4B00', fontWeight: 600 }}>Sin profesor jefe</span>}
                  {canEdit && <span style={{ color: primary, fontSize: 12,
                    fontWeight: 700 }}>{course.head_teacher ? 'cambiar' : 'definir'}</span>}
                </button>
              )}
              <span>· {course.student_count} alumnos</span>
              <button onClick={() => setTab('subjects')}
                style={{ background: 'none', border: 'none', padding: 0, font: 'inherit',
                  color: 'inherit', cursor: 'pointer', display: 'flex', alignItems: 'center',
                  gap: 6 }}>
                · {course.subjects?.length || 0} asignaturas
                {canEdit && !course.subjects?.length && (
                  <span style={{ color: primary, fontSize: 12, fontWeight: 700 }}>agregar</span>
                )}
              </button>
            </div>
          </div>
          {canEdit && (
            <Link to={`/students/import?course_id=${id}`} className="btn btn-secondary" style={{ textDecoration: 'none' }}>
              📥 Importar Libro de Matrícula
            </Link>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="tabs">
        {[['students','👥 Alumnos'],['subjects','📖 Asignaturas']].map(([key, label]) => (
          <button key={key} className={`tab ${tab === key ? 'active' : ''}`} onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>

      {/* Alumnos */}
      {tab === 'students' && (
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
            <h3 style={{ fontWeight: 700, color: '#2B1B14' }}>Alumnos matriculados ({course.students?.length})</h3>
            {canEdit && (
              <button className="btn btn-primary btn-sm" onClick={() => setShowEnroll(true)} style={{ background: primary }}>
                ➕ Matricular
              </button>
            )}
          </div>
          {course.students?.length === 0 ? (
            <div className="illustration-area"><div className="illustration">👤</div><h3>Sin alumnos</h3><p>Matricula alumnos en este curso</p></div>
          ) : (
            <div className="table-wrapper">
              <table>
                <thead><tr><th>#</th><th>Alumno</th><th>RUT</th><th>Email</th><th>Acciones</th></tr></thead>
                <tbody>
                  {course.students?.map((e, i) => (
                    <tr key={e.id}>
                      <td style={{ color: '#9C8A7E', fontWeight: 600 }}>{i + 1}</td>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <UserAvatar
                            userId={e.student_id}
                            firstName={e.student?.first_name}
                            lastName={e.student?.last_name}
                            hasPhoto={e.student?.has_photo}
                            size={34}
                            color={avatarColor(e.student_id)}
                          />
                          <Link to={`/students/${e.student_id}/life`} style={{ fontWeight: 600, color: primary, textDecoration: 'none' }}
                            onMouseEnter={ev => ev.target.style.textDecoration='underline'}
                            onMouseLeave={ev => ev.target.style.textDecoration='none'}>
                            {e.student?.first_name} {e.student?.last_name}
                          </Link>
                        </div>
                      </td>
                      <td style={{ color: '#6B5446' }}>{e.student?.rut || '—'}</td>
                      <td style={{ color: '#6B5446' }}>{e.student?.email}</td>
                      <td>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <Link to={`/students/${e.student_id}/life`} className="btn btn-secondary btn-sm">📋 Hoja de vida</Link>
                          <Link to={`/students/${e.student_id}/ficha`} className="btn btn-secondary btn-sm">{canEdit ? '✏️ Editar ficha' : '🗂️ Ver ficha'}</Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Asignaturas */}
      {tab === 'subjects' && (
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
            <h3 style={{ fontWeight: 700, color: '#2B1B14' }}>Asignaturas ({course.subjects?.length})</h3>
            {canEdit && (
              <button className="btn btn-primary btn-sm" onClick={() => setShowAddSubject(true)} style={{ background: primary }}>
                ➕ Agregar asignatura
              </button>
            )}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 14 }}>
            {course.subjects?.map(cs => {
              const currInfo = buildCurriculumUrl(cs.subject?.name, course.level);
              return (
                <div key={cs.id} style={{
                  borderRadius: 12, border: `1.5px solid ${cs.subject?.color ? cs.subject.color + '40' : '#ECE8E3'}`,
                  background: '#fff', overflow: 'hidden',
                  boxShadow: '0 1px 4px rgba(0,0,0,0.04)',
                  transition: 'box-shadow 0.2s, transform 0.2s',
                }}>
                  {/* Franja de color */}
                  <div style={{ height: 5, background: cs.subject?.color || primary }} />

                  <div style={{ padding: '14px 16px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
                      <div style={{ width: 36, height: 36, borderRadius: 9, background: (cs.subject?.color || primary) + '22',
                        display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 18, flexShrink: 0 }}>
                        {getSubjectEmoji(cs.subject?.name)}
                      </div>
                      <div>
                        <p style={{ fontWeight: 700, fontSize: 14, color: '#2B1B14', margin: 0 }}>{cs.subject?.name}</p>
                        {cs.subject?.code && (
                          <span style={{ fontSize: 10, fontWeight: 700, color: cs.subject?.color || primary }}>
                            {cs.subject.code}
                          </span>
                        )}
                      </div>
                    </div>

                    {canEdit ? (
                      <div style={{ margin: '0 0 12px', display: 'flex', flexDirection: 'column',
                        gap: 7 }}>
                        <select value={cs.teacher_id || ''}
                          onChange={e => cambiarAsignatura(cs.id, 'teacher_id',
                            e.target.value ? parseInt(e.target.value) : null)}
                          style={{ width: '100%', padding: '6px 9px', border: '1px solid #ECE8E3',
                            borderRadius: 7, fontSize: 12.5, fontFamily: 'inherit',
                            color: cs.teacher ? '#5C463A' : '#7A4B00' }}>
                          <option value="">Sin profesor</option>
                          {allTeachers.map(t => (
                            <option key={t.id} value={t.id}>{t.first_name} {t.last_name}{t.role === 'admin' ? ' (Administrador)' : t.role === 'directivo' ? ' (Directivo)' : ''}</option>
                          ))}
                        </select>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                          <input type="number" min={0} max={45} defaultValue={cs.hours_per_week}
                            onBlur={e => {
                              const n = parseInt(e.target.value);
                              if (!isNaN(n) && n !== cs.hours_per_week) {
                                cambiarAsignatura(cs.id, 'hours_per_week', n);
                              }
                            }}
                            style={{ width: 58, padding: '6px 9px', border: '1px solid #ECE8E3',
                              borderRadius: 7, fontSize: 12.5, fontFamily: 'inherit',
                              textAlign: 'center' }} />
                          <span style={{ fontSize: 12, color: '#6B5446', flex: 1 }}>hrs/semana</span>
                          <button onClick={() => quitarAsignatura(cs)} title="Quitar del curso"
                            style={{ background: '#FEF1EB', border: '1px solid #F8C4AE',
                              borderRadius: 7, cursor: 'pointer', color: '#B8321B',
                              fontSize: 11, padding: '4px 9px', fontWeight: 650 }}>Quitar</button>
                        </div>
                      </div>
                    ) : (
                      <p style={{ fontSize: 12, color: '#6B5446', margin: '0 0 12px' }}>
                        {cs.teacher ? `${cs.teacher.first_name} ${cs.teacher.last_name}` : 'Sin profesor'}<br />
                        {cs.hours_per_week} hrs/semana
                      </p>
                    )}

                    {/* Botón ficha del currículo */}
                    <Link
                      to={`/courses/${id}/subject/${cs.id}`}
                      style={{
                        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                        padding: '7px 0',
                        background: cs.subject?.color ? cs.subject.color + '15' : primary + '15',
                        color: cs.subject?.color || primary,
                        borderRadius: 8,
                        fontSize: 12, fontWeight: 700,
                        textDecoration: 'none',
                        border: `1px solid ${cs.subject?.color ? cs.subject.color + '30' : primary + '30'}`,
                        transition: 'background 0.15s'
                      }}
                      onMouseEnter={e => e.currentTarget.style.background = (cs.subject?.color || primary) + '28'}
                      onMouseLeave={e => e.currentTarget.style.background = (cs.subject?.color || primary) + '15'}
                    >
                      📋 Ver ficha
                      {currInfo && <span style={{ fontSize: 10, opacity: 0.7 }}>· Mineduc</span>}
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Modal matricular */}
      {showEnroll && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setShowEnroll(false)}>
          <div className="modal" style={{ maxWidth: 420 }}>
            <div className="modal-header"><h3>➕ Matricular alumno</h3><button className="modal-close" onClick={() => setShowEnroll(false)}>✕</button></div>
            <div className="modal-body">
              <div className="form-group">
                <label>Seleccionar alumno</label>
                <select value={enrollStudent} onChange={e => setEnrollStudent(e.target.value)}>
                  <option value="">Elegir alumno...</option>
                  {unenrolled.map(s => <option key={s.id} value={s.id}>{s.first_name} {s.last_name} — {s.rut || s.email}</option>)}
                </select>
              </div>
            </div>
            <div className="modal-footer">
              <button className="btn btn-secondary" onClick={() => setShowEnroll(false)}>Cancelar</button>
              <button className="btn btn-primary" onClick={handleEnroll} style={{ background: primary }}>Matricular</button>
            </div>
          </div>
        </div>
      )}

      {/* Modal agregar asignatura */}
      {showAddSubject && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setShowAddSubject(false)}>
          <div className="modal" style={{ maxWidth: 420 }}>
            <div className="modal-header"><h3>📖 Agregar asignatura</h3><button className="modal-close" onClick={() => setShowAddSubject(false)}>✕</button></div>
            <div className="modal-body">
              <div className="form-grid">
                <div className="form-group" style={{ gridColumn: '1/-1' }}>
                  <label>Asignatura</label>
                  <select value={subjectForm.subject_id} onChange={e => setSubjectForm({...subjectForm, subject_id: e.target.value})}>
                    <option value="">Elegir...</option>
                    {allSubjects.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                </div>
                <div className="form-group" style={{ gridColumn: '1/-1' }}>
                  <label>Profesor</label>
                  <select value={subjectForm.teacher_id} onChange={e => setSubjectForm({...subjectForm, teacher_id: e.target.value})}>
                    <option value="">Sin asignar</option>
                    {allTeachers.map(t => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}{t.role === 'admin' ? ' (Administrador)' : t.role === 'directivo' ? ' (Directivo)' : ''}</option>)}
                  </select>
                </div>
                <div className="form-group">
                  <label>Horas por semana</label>
                  <input type="number" min="1" max="20" value={subjectForm.hours_per_week}
                    onChange={e => setSubjectForm({...subjectForm, hours_per_week: +e.target.value})} />
                </div>
              </div>
            </div>
            <div className="modal-footer">
              <button className="btn btn-secondary" onClick={() => setShowAddSubject(false)}>Cancelar</button>
              <button className="btn btn-primary" onClick={handleAddSubject} style={{ background: primary }}>Agregar</button>
            </div>
          </div>
        </div>
      )}
      {toast && <div className="toast-container"><div className={`toast toast-${toast.type}`}>{toast.msg}</div></div>}
    </div>
  );
}
