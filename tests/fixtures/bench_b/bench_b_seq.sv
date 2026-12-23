// Bench B's virtual sequences, one class per idiom of plan §3
// (docs/plan/pss-uvm-pkg-plan.md). They start on null and reach the bench
// through `env`, which the caller sets or pre_body takes from the parent.
`include "uvm_macros.svh"
package bench_b_seq_pkg;
  import uvm_pkg::*;
  import bench_b_ral_pkg::*;
  import bench_b_env_pkg::*;

  // One transfer: the random choices, held by sequences in a plain handle.
  class dma_xfer extends uvm_object;
    `uvm_object_utils(dma_xfer)
    int unsigned     num_ch   = 4;        // set from the configuration
    bit              hs       = 0;        // paced by the handshake agent
    bit [3:0]        not_ch   = 0;        // channels to stay away from
    protected bit [3:0] m_ch_mask;
    rand bit [2:0]   ch;
    rand bit [4:0]   words;
    rand bit [2:0]   prio;
    rand bit         int_en;
    rand bit [31:0]  src, dst;

    constraint c_ch    { ch < num_ch; }
    constraint c_mask  { ((m_ch_mask >> ch) & 1) == 1; }
    constraint c_words { words inside {[1:16]}; words dist { 1 := 2, [2:15] :/ 4, 16 := 1 }; }
    constraint c_align { src[1:0] == 0; dst[1:0] == 0; }
    constraint c_win   { src < MEM_BYTES; dst < MEM_BYTES;
                         src + 4 * words <= MEM_BYTES; dst + 4 * words <= MEM_BYTES; }
    // Each channel has a quarter of either half: parallel transfers never meet.
    constraint c_apart { src[11] != dst[11]; src[10:9] == ch[1:0]; dst[10:9] == ch[1:0];
                         src[8:0] <= 448; dst[8:0] <= 448; }

    function new(string name = "dma_xfer"); super.new(name); endfunction
    function void pre_randomize();
      m_ch_mask = ~not_ch;
      c_mask.constraint_mode(not_ch != 0);
    endfunction
    function void post_randomize();
      prio = dma_cfg::safe_prio(ch, prio);
    endfunction
    function bit [31:0] csr_word();
      return {25'd0, prio, 1'b0, int_en, hs, 1'b1};
    endfunction
  endclass

  // No body: only what the other virtual sequences share.
  class dma_vseq_base extends uvm_sequence;
    `uvm_object_utils(dma_vseq_base)
    dma_env env;
    function new(string name = "dma_vseq_base"); super.new(name); endfunction
    virtual task pre_body();
      dma_vseq_base p;
      if (env == null && $cast(p, get_parent_sequence())) env = p.env;
      if (env == null) `uvm_fatal("VSEQ", "env not set")
    endtask
    task clks(int unsigned n);
      repeat (n) @(posedge env.vif.clk);
    endtask
    task reg_wr(uvm_reg rg, bit [31:0] v);
      uvm_status_e st;
      rg.write(st, v, .parent(this));
      if (st != UVM_IS_OK) `uvm_error("VSEQ", {"write ", rg.get_name()})
    endtask
    task reg_rd(uvm_reg rg, output bit [31:0] v);
      uvm_status_e   st;
      uvm_reg_data_t d;
      rg.read(st, d, .parent(this));
      if (st != UVM_IS_OK) `uvm_error("VSEQ", {"read ", rg.get_name()})
      v = d[31:0];
    endtask
  endclass

  // Plain rand fields and an output, on the env handle.
  class dma_word_vseq extends dma_vseq_base;
    `uvm_object_utils(dma_word_vseq)
    rand bit [1:0]  ch;
    rand bit [31:0] value;
    bit [31:0]      rdata;
    constraint c_value { value[1:0] == 0; value < 'h1000; }
    function new(string name = "dma_word_vseq"); super.new(name); endfunction
    task body();
      reg_wr(env.regs.bank[ch].src, value);
      reg_rd(env.regs.bank[ch].src, rdata);
      if (rdata != value)
        `uvm_error("DMA_CHECK", $sformatf("SRC%0d reads %h, wrote %h", ch, rdata, value))
      `uvm_info("DMA_WORD", $sformatf("ch=%0d value='h%0h", ch, value), UVM_LOW)
    endtask
  endclass

  // Programs a channel. Its field `start` hides the sequence's start().
  class dma_cfg_seq extends dma_vseq_base;
    `uvm_object_utils(dma_cfg_seq)
    dma_xfer xfer;
    bit      start = 1;    // set the enable bit as well
    function new(string name = "dma_cfg_seq"); super.new(name); endfunction
    task body();
      dma_ch_regs b = env.regs.bank[xfer.ch[1:0]];
      reg_wr(b.sz, 32'(xfer.words));
      reg_wr(b.src, xfer.src);
      reg_wr(b.dst, xfer.dst);
      reg_wr(b.csr, xfer.csr_word() & ~32'(!start));
    endtask
  endclass

  // Services the interrupt line until request_stop(); the test forks it.
  class dma_csr_val extends uvm_object;
    `uvm_object_utils(dma_csr_val)
    bit [31:0] csr;
    function new(string name = "dma_csr_val"); super.new(name); endfunction
  endclass

  class dma_isr_vseq extends dma_vseq_base;
    `uvm_object_utils(dma_isr_vseq)
    bit          stop_req;
    bit          busy;
    int unsigned n_irq;
    function new(string name = "dma_isr_vseq"); super.new(name); endfunction
    static function uvm_event done_ev(int unsigned ch);
      return uvm_event_pool::get_global($sformatf("dma_ch%0d_done", ch));
    endfunction
    task body();
      reg_wr(env.regs.int_msk, 32'hf);
      while (!stop_req) begin
        bit [31:0] src, v;
        while (!env.m_dma.irq() && !stop_req) clks(1);
        if (stop_req) break;
        busy = 1;
        n_irq++;
        reg_rd(env.regs.int_src, src);
        for (int unsigned ch = 0; ch < 4; ch++) if (src[ch]) begin
          dma_csr_val cv = dma_csr_val::type_id::create("cv");
          reg_rd(env.regs.bank[ch].csr, v);
          cv.csr = v;
          done_ev(ch).trigger(cv);
        end
        busy = 0;
      end
    endtask
    task request_stop();
      stop_req = 1;
      while (busy) clks(1);
    endtask
  endclass

  // One transfer, start to end: fills the source by the back door, programs
  // the channel, and waits for the ISR's event or polls.
  class dma_xfer_seq extends dma_vseq_base;
    `uvm_object_utils(dma_xfer_seq)
    dma_xfer     xfer;
    int          stop_after = -1;    // >= 0: give up waiting after this many polls
    int unsigned poll_clks  = 8;
    bit          check_dst  = 1;
    bit [31:0]   csr_end;
    protected bit [31:0] m_src[$];
    function new(string name = "dma_xfer_seq"); super.new(name); endfunction
    task body();
      dma_cfg_seq  cfg = dma_cfg_seq::type_id::create("cfg");
      hs_req_seq   hs;
      uvm_event    ev = dma_isr_vseq::done_ev(xfer.ch);
      for (int unsigned i = 0; i < xfer.words; i++) begin
        bit [31:0] d = $urandom;
        m_src.push_back(d);
        env.m_dma.mem[xfer.src / 4 + i] = d;
      end
      ev.reset();
      cfg.env  = env;
      cfg.xfer = xfer;
      begin
        uvm_sequence_base s = cfg;   // cfg.start is a field
        s.start(null, this);
      end
      if (xfer.hs) begin
        hs = hs_req_seq::type_id::create("hs");
        hs.ch = 32'(xfer.ch);
        hs.n_req = 32'(xfer.words);
        hs.start(env.m_hs.m_seqr, this);
      end
      if (xfer.int_en) begin
        uvm_object  o;
        dma_csr_val cv;
        ev.wait_ptrigger_data(o);
        if ($cast(cv, o)) csr_end = cv.csr;
      end else
        for (int p = 0; stop_after < 0 || p < stop_after; p++) begin
          reg_rd(env.regs.bank[xfer.ch[1:0]].csr, csr_end);
          if (csr_end[8]) break;
          clks(poll_clks);
        end
      if (check_dst) foreach (m_src[i])
        if (env.m_dma.mem[xfer.dst / 4 + i] !== m_src[i])
          `uvm_error("DMA_DATA", $sformatf("word %0d of ch%0d", i, xfer.ch))
    endtask
  endclass

  // Transfers at once, as many as `n`, known only at run time.
  class dma_par_vseq extends dma_vseq_base;
    `uvm_object_utils(dma_par_vseq)
    int unsigned      num_ch = 4;
    rand int unsigned n;
    rand bit [2:0]    chs[];
    bit               force_poll = 0;
    dma_xfer          xfers[$];     // in: optional
    dma_xfer_seq      seqs[$];      // out: one per transfer
    constraint c_n   { n inside {[1:num_ch]}; chs.size() == n; }
    constraint c_chs { unique {chs}; foreach (chs[i]) chs[i] < num_ch; }
    function new(string name = "dma_par_vseq"); super.new(name); endfunction
    task body();
      if (xfers.size() == 0) foreach (chs[i]) begin
        dma_xfer x = dma_xfer::type_id::create($sformatf("x%0d", i));
        x.num_ch = num_ch;
        x.hs = 0;
        if (!x.randomize() with { ch == local::chs[i]; })
          `uvm_fatal("PAR", "xfer randomize failed")
        if (force_poll) x.int_en = 0;
        xfers.push_back(x);
      end
      seqs.delete();
      foreach (xfers[i]) begin
        dma_xfer_seq s = dma_xfer_seq::type_id::create($sformatf("s%0d", i));
        s.env = env;
        s.xfer = xfers[i];
        seqs.push_back(s);
      end
      fork begin
        foreach (seqs[i]) begin
          automatic int k = i;
          fork seqs[k].start(null, this); join_none
        end
        wait fork;
      end join
    endtask
  endclass
endpackage
