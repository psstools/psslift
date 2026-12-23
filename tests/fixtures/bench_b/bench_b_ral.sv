// Bench B's register model, in the shape PeakRDL-uvm generates: an
// interrupt mask and source, and a bank of registers per channel.
`include "uvm_macros.svh"
package bench_b_ral_pkg;
  import uvm_pkg::*;

  // One read/write field of 32 bits.
  class dma_word_reg extends uvm_reg;
    rand uvm_reg_field v;
    function new(string name = "dma_word_reg");
      super.new(name, 32, UVM_NO_COVERAGE);
    endfunction
    virtual function void build();
      this.v = new("v");
      this.v.configure(this, 32, 0, "RW", 0, 'h0, 1, 1, 0);
    endfunction
  endclass

  // One bit per channel, set by the design; reading does not clear it.
  class dma_intsrc_reg extends uvm_reg;
    rand uvm_reg_field ch;
    function new(string name = "dma_intsrc_reg");
      super.new(name, 32, UVM_NO_COVERAGE);
    endfunction
    virtual function void build();
      this.ch = new("ch");
      this.ch.configure(this, 4, 0, "RO", 1, 'h0, 1, 1, 0);
    endfunction
  endclass

  class dma_csr_reg extends uvm_reg;
    rand uvm_reg_field ch_en;
    rand uvm_reg_field hs;
    rand uvm_reg_field ine;
    rand uvm_reg_field prio;
    rand uvm_reg_field done;
    function new(string name = "dma_csr_reg");
      super.new(name, 32, UVM_NO_COVERAGE);
    endfunction
    virtual function void build();
      this.ch_en = new("ch_en");
      this.ch_en.configure(this, 1, 0, "RW", 1, 'h0, 1, 1, 0);
      this.hs = new("hs");
      this.hs.configure(this, 1, 1, "RW", 0, 'h0, 1, 1, 0);
      this.ine = new("ine");
      this.ine.configure(this, 1, 2, "RW", 0, 'h0, 1, 1, 0);
      this.prio = new("prio");
      this.prio.configure(this, 3, 4, "RW", 0, 'h0, 1, 1, 0);
      this.done = new("done");
      this.done.configure(this, 1, 8, "RC", 1, 'h0, 1, 1, 0);
    endfunction
  endclass

  class dma_ch_regs extends uvm_reg_block;
    rand dma_csr_reg  csr;
    rand dma_word_reg sz;
    rand dma_word_reg src;
    rand dma_word_reg dst;
    function new(string name = "dma_ch_regs");
      super.new(name);
    endfunction
    virtual function void build();
      this.default_map = create_map("reg_map", 0, 4, UVM_LITTLE_ENDIAN);
      this.csr = new("csr");
      this.csr.configure(this);
      this.csr.build();
      this.default_map.add_reg(this.csr, 'h0);
      this.sz = new("sz");
      this.sz.configure(this);
      this.sz.build();
      this.default_map.add_reg(this.sz, 'h4);
      this.src = new("src");
      this.src.configure(this);
      this.src.build();
      this.default_map.add_reg(this.src, 'h8);
      this.dst = new("dst");
      this.dst.configure(this);
      this.dst.build();
      this.default_map.add_reg(this.dst, 'hc);
    endfunction
  endclass

  class dma_regs extends uvm_reg_block;
    rand dma_word_reg   int_msk;
    rand dma_intsrc_reg int_src;
    rand dma_ch_regs    bank[4];
    function new(string name = "dma_regs");
      super.new(name);
    endfunction
    virtual function void build();
      this.default_map = create_map("reg_map", 0, 4, UVM_LITTLE_ENDIAN);
      this.int_msk = new("int_msk");
      this.int_msk.configure(this);
      this.int_msk.build();
      this.default_map.add_reg(this.int_msk, 'h0);
      this.int_src = new("int_src");
      this.int_src.configure(this);
      this.int_src.build();
      this.default_map.add_reg(this.int_src, 'h4);
      foreach (this.bank[i0]) begin
        this.bank[i0] = new($sformatf("bank[%0d]", i0));
        this.bank[i0].configure(this);
        this.bank[i0].build();
        this.default_map.add_submap(this.bank[i0].default_map, 'h20 + i0*'h10);
      end
    endfunction
  endclass
endpackage
