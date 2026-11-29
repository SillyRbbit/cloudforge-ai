import { createContext, useContext, useId, useState, type ReactNode } from "react";
import styles from "./terraform-plan-practice.module.css";

const ResultExercises = createContext<{
  openId: string | null;
  setOpenId: (id: string | null) => void;
} | null>(null);

export function TerraformResultExercises({ children }: { children: ReactNode }) {
  const [openId, setOpenId] = useState<string | null>(null);
  return <ResultExercises.Provider value={{ openId, setOpenId }}>{children}</ResultExercises.Provider>;
}

export function TerraformExerciseDisclosure({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  const group = useContext(ResultExercises);
  const [localOpen, setLocalOpen] = useState(false);
  const open = group ? group.openId === id : localOpen;
  return <div className={styles.practice}>
    <button id={id} type="button" className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={event => {
        if (group) group.setOpenId(open ? null : id);
        else setLocalOpen(!open);
        if (open) event.currentTarget.focus();
      }}>{title}</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && children}
    </section>
  </div>;
}
