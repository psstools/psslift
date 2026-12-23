// Bench A, P1 subset (plan P1a): two leaf sequences, a derived one, two
// reactive ones and an abstract base, on one bus agent; and types_seq, one
// field per design §6.2 row (P1b.2).
`include "uvm_macros.svh"
package bench_a;
  import uvm_pkg::*;

  typedef enum bit [1:0] {READ, WRITE, IDLE} op_e;

  class bus_item extends uvm_sequence_item;
    rand op_e      op;
    rand bit [31:0] addr;
    rand bit [31:0] data;
    bit [31:0]     rdata;
    `uvm_object_utils(bus_item)
    function new(string name = "bus_item"); super.new(name); endfunction
  endclass

  class bus_sequencer extends uvm_sequencer #(bus_item);
    `uvm_component_utils(bus_sequencer)
    function new(string name, uvm_component parent); super.new(name, parent); endfunction
  endclass

  // Abstract base: fields every bus sequence shares.
  virtual class bus_base_seq extends uvm_sequence #(bus_item);
    rand bit [31:0] base_addr;
    rand int unsigned count;
    `uvm_declare_p_sequencer(bus_sequencer)
    function new(string name = "bus_base_seq"); super.new(name); endfunction
    constraint c_count { count inside {[1:8]}; }
  endclass

  // Leaf: one write.
  class write_seq extends bus_base_seq;
    rand bit [31:0] wdata;
    `uvm_object_utils(write_seq)
    function new(string name = "write_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do_with(req, { op == WRITE; addr == base_addr; data == wdata; })
    endtask
  endclass

  // Leaf: one read; rdata is an output (assigned, never read first).
  class read_seq extends uvm_sequence #(bus_item);
    rand bit [31:0] addr;
    bit [31:0] rdata;
    int unsigned scratch;
    `uvm_object_utils(read_seq)
    function new(string name = "read_seq"); super.new(name); endfunction
    virtual task body();
      scratch = scratch + 1;
      req = bus_item::type_id::create("req");
      start_item(req);
      if (!req.randomize() with { op == READ; addr == local::addr; })
        `uvm_error("RND", "randomize failed")
      finish_item(req);
      rdata = req.rdata;
    endtask
  endclass

  // Derived: inherits base_addr/count/wdata; turns off randomization of count.
  class burst_write_seq extends write_seq;
    randc bit [3:0] tag;
    `uvm_object_utils(burst_write_seq)
    function new(string name = "burst_write_seq");
      super.new(name);
      count.rand_mode(0);
    endfunction
    virtual task body();
      repeat (count) super.body();
    endtask
  endclass

  // Reactive: answers requests forever; left in the bench.
  class responder_seq extends uvm_sequence #(bus_item);
    `uvm_object_utils(responder_seq)
    function new(string name = "responder_seq"); super.new(name); endfunction
    virtual task body();
      forever begin
        `uvm_do(req)
      end
    endtask
  endclass

  // Reactive: a response loop with no start.
  class resp_loop_seq extends uvm_sequence #(bus_item);
    `uvm_object_utils(resp_loop_seq)
    function new(string name = "resp_loop_seq"); super.new(name); endfunction
    virtual task body();
      while (1) begin
        get_response(rsp);
      end
    endtask
  endclass

  typedef struct packed { bit [3:0] lo; bit [3:0] hi; } pair_t;
  typedef bit [7:0] byte_t;

  // Leaf: one rand field per design §6.2 row (P1b.2).
  class types_seq extends uvm_sequence #(bus_item);
    typedef enum {SLOW = 2, FAST = 5} speed_e;
    rand bit            t_bit;
    rand bit [7:0]      t_bits;
    rand byte unsigned  t_ubyte;
    rand longint unsigned t_ulong;
    rand byte_t         t_alias;
    rand bit signed [11:0] t_sbits;
    rand byte           t_byte;
    rand shortint       t_short;
    rand longint        t_long;
    rand logic [3:0]    t_logic;
    rand reg            t_reg;
    rand integer        t_integer;
    rand int            t_int;
    rand op_e           t_enum;
    rand speed_e        t_cenum;
    rand pair_t         t_struct;
    rand bit [7:0]      t_fixed[4];
    rand op_e           t_enums[2];
    rand bit [99:0]     t_wide;
    rand bit [7:0]      t_dyn[];
    rand bit [7:0]      t_queue[$];
    rand bit [7:0]      t_assoc[int];
    rand bus_item       t_handle;
    rand bit [7:0]      t_dyn2[2][];
    // SV allows none of these to be rand; §6.2 for them is tested on these.
    string              t_str;
    real                t_real;
    chandle             t_chandle;
    event               t_event;
    int unsigned        t_count;
    localparam int LIM = 12;
    // One block per design §6.3 row (P1b.3); c_resid items all stay SV.
    constraint c_expr {
      t_bits < 8'd200;
      t_sbits >= -4;
      (t_ubyte & 8'h0f) != 0;
      t_bits[3:0] == t_logic;
      t_bits[7] == 1'b0;
      (t_ulong >> 2) < 100;
      t_fixed[1] != t_fixed[2];
      t_struct.lo > 0;
      t_bit;
      !t_reg;
      t_short == LIM;
      t_int == (t_bit ? 3 : 4);
      t_alias + t_ubyte < 9'd300;
    }
    constraint c_cast { t_byte < t_int; }
    constraint c_in {
      t_bits inside {[1:16], 20, t_ubyte};
      t_enum inside {WRITE, READ};
      t_cenum == FAST;
    }
    constraint c_dist { t_long dist {0 := 1, [1:3] :/ 6, 4}; soft t_short == 5; }
    constraint c_impl {
      t_bit -> t_bits > 3;
      t_bits == 0 -> { t_ubyte < 2; t_long > 1; }
    }
    constraint c_if { if (t_enum == READ) t_int < 10; else { t_int > 20; } }
    constraint c_each {
      foreach (t_fixed[i]) t_fixed[i] < 100;
      unique {t_fixed[0], t_bits};
      solve t_bits before t_ubyte;
    }
    constraint c_resid {
      t_short == lim();
      t_int == t_count;
      t_dyn.size() == 2;
      t_long inside {[t_count:5]};
      t_int dist {1 := t_count};
      foreach (t_dyn[i]) t_dyn[i] < 5;
      (t_bits ~^ t_ubyte) == 0;
      unique {t_bits[3:0], t_ubyte[3:0]};
      t_bit -> t_short == lim();
    }
    constraint c_soft { soft t_int > 0; }
    constraint c_nosoft { t_ubyte < 50; disable soft t_int; }
    constraint c_mode { t_short < 100; }
    function int lim(); return 3; endfunction
    function void pre_randomize(); c_mode.constraint_mode(0); t_count = 3; endfunction
    `uvm_object_utils(types_seq)
    function new(string name = "types_seq"); super.new(name); endfunction
    virtual task body();
      `uvm_do(req)
    endtask
  endclass
endpackage
