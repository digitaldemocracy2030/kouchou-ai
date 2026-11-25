import KV.Tree

namespace KV.Tree

/-! Report counts use the complete opinion paths. Paths below are stored in reverse order so that
their head is the cluster where the opinion is attached, including an internal node or the root. -/

inductive CountPath (parent : Nat → Option Nat) : List Nat → Prop where
  | root (r : Nat) : parent r = none → CountPath parent [r]
  | step {p : Nat} {rest : List Nat} (child : Nat) :
      parent child = some p → CountPath parent (p :: rest) → CountPath parent (child :: p :: rest)

def countAt (paths : List (List Nat)) (node : Nat) : Nat :=
  (paths.map (fun path => path.count node)).sum

def directAt (paths : List (List Nat)) (node : Nat) : Nat :=
  paths.countP (fun path => path.head? == some node)

private theorem sum_map_add {α : Type} (xs : List α) (f g : α → Nat) :
    (xs.map (fun x => f x + g x)).sum = (xs.map f).sum + (xs.map g).sum := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp only [List.map_cons, List.sum_cons, ih]; omega

private theorem sum_map_zero (nodes : List Nat) : (nodes.map (fun _ => (0 : Nat))).sum = 0 := by
  induction nodes with
  | nil => rfl
  | cons _ _ ih => simp [ih]

private theorem sum_count_bump (children path : List Nat) (child : Nat) :
    (children.map (fun node => (child :: path).count node)).sum =
      (children.map (fun node => path.count node)).sum + children.count child := by
  induction children with
  | nil => rfl
  | cons node children ih =>
    simp only [List.map_cons, List.sum_cons]
    rw [ih]
    simp only [List.count_cons, beq_iff_eq]
    by_cases eq : child = node
    · subst node; simp; omega
    · simp [eq, Ne.symm eq]; omega

private theorem at_each_path {parent : Nat → Option Nat} {node : Nat} {children : List Nat}
    (distinct : children.Nodup) (exactChildren : ∀ c, c ∈ children ↔ parent c = some node)
    {path : List Nat} (valid : CountPath parent path) :
    path.count node = (if path.head? = some node then 1 else 0) +
      (children.map (fun c => path.count c)).sum := by
  have childCount (c : Nat) : children.count c = if parent c = some node then 1 else 0 := by
    by_cases h : parent c = some node
    · have mem := (exactChildren c).2 h
      simp [h, (List.nodup_iff_count_of_mem.1 distinct) c mem]
    · simp [h, List.count_eq_zero.2 (mt (exactChildren c).1 h)]
  induction valid with
  | root r isRoot =>
    rw [sum_count_bump children [] r, childCount r]
    simp [isRoot, List.count_cons, beq_iff_eq, sum_map_zero]
  | @step p rest c edge _ ih =>
    rw [sum_count_bump children (p :: rest) c, childCount c]
    simp only [List.head?_cons, Option.some.injEq, edge] at ih ⊢
    rw [List.count_cons]
    simp only [beq_iff_eq]
    by_cases attaching : c = node <;> by_cases under : p = node <;>
      simp [attaching, under] at ih ⊢ <;> omega

/-! The equality also applies to any filtered subset: filtering removes entire paths, so the
validity premise continues to hold. -/
theorem count_eq_direct_add_children (parent : Nat → Option Nat) (node : Nat) (children : List Nat)
    (distinct : children.Nodup) (exactChildren : ∀ c, c ∈ children ↔ parent c = some node)
    (paths : List (List Nat)) (valid : ∀ p ∈ paths, CountPath parent p) :
    countAt paths node = directAt paths node + (children.map (countAt paths)).sum := by
  induction paths with
  | nil =>
    simp only [directAt, List.countP_nil, Nat.zero_add]
    exact (sum_map_zero children).symm
  | cons path paths ih =>
    have one := at_each_path distinct exactChildren (valid path (by simp))
    specialize ih (fun p hp => valid p (by simp [hp]))
    have childSum : (children.map (countAt (path :: paths))).sum =
        (children.map (fun c => path.count c)).sum + (children.map (countAt paths)).sum :=
      sum_map_add children (fun c => path.count c) (countAt paths)
    change path.count node + countAt paths node = _
    rw [childSum]
    simp only [directAt, List.countP_cons, beq_iff_eq] at ih ⊢
    omega

private theorem sum_map_le_of_sublist {shown all : List Nat} (subset : shown.Sublist all) (f : Nat → Nat) :
    (shown.map f).sum ≤ (all.map f).sum := by
  induction subset with
  | slnil => simp
  | cons a _ ih => simpa using Nat.le_trans ih (Nat.le_add_left _ (f a))
  | cons_cons a _ ih => simpa using Nat.add_le_add_left ih (f a)

/-- Omitting child clusters or directly attached opinions from the figure cannot exceed its parent total. -/
theorem shown_total_le_count (parent : Nat → Option Nat) (node : Nat) (children : List Nat)
    (distinct : children.Nodup) (exactChildren : ∀ c, c ∈ children ↔ parent c = some node)
    (paths : List (List Nat)) (valid : ∀ p ∈ paths, CountPath parent p)
    (shownChildren : List Nat) (subset : shownChildren.Sublist children)
    (shownDirect : Nat) (bounded : shownDirect ≤ directAt paths node) :
    shownDirect + (shownChildren.map (countAt paths)).sum ≤ countAt paths node := by
  rw [count_eq_direct_add_children parent node children distinct exactChildren paths valid]
  exact Nat.add_le_add bounded (sum_map_le_of_sublist subset (countAt paths))

end KV.Tree
