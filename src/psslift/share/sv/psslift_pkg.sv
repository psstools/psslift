// psslift_pkg -- support code for the glue psslift generates (design §7.1).
// Compile after uvm_pkg and before any <root>_lift_glue_pkg.
package psslift_pkg;
  import uvm_pkg::*;
  `include "uvm_macros.svh"

  // +psslift.root=<path> runs the model under another env instance than the
  // one it was lifted with (psslift uvm --root-inst): a path under `from`,
  // the lifted root, is looked up under <path> instead.
  class psslift_root;
    protected static bit    m_read;
    protected static string m_to;

    static function string map(string inst, string from);
      if (!m_read) begin
        m_read = 1;
        void'($value$plusargs("psslift.root=%s", m_to));
      end
      if (m_to == "" || m_to == from)
        return inst;
      if (inst == from)
        return m_to;
      if (inst.len() > from.len() && inst.substr(0, from.len()) == {from, "."})
        return {m_to, inst.substr(from.len(), inst.len() - 1)};
      return inst;
    endfunction
  endclass

  // The component at UVM path `inst` as a T. The lifted model passes each
  // action's instance path; the first lookup walks the UVM tree, later ones
  // come from the cache.
  class psslift_find #(type T = uvm_component);
    protected static T m_cache[string];

    static function T at(string inst);
      uvm_component c;
      T t;
      if (m_cache.exists(inst))
        return m_cache[inst];
      c = uvm_root::get().find(inst);
      if (c == null) begin
        `uvm_fatal("PSSLIFT", $sformatf("no component at '%s' (the inst of a lifted action)", inst))
        return null;
      end
      if (!$cast(t, c)) begin
        `uvm_fatal("PSSLIFT", $sformatf("component '%s' is a %s, not the sequencer type the lifted sequence needs", inst, c.get_type_name()))
        return null;
      end
      m_cache[inst] = t;
      return t;
    endfunction
  endclass
endpackage
