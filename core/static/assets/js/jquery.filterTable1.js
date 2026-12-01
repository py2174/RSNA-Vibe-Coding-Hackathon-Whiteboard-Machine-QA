/*!
 * Filter Table 1.1
 * http://filtertable.ivanvasquez.net/
 * Ivan Vasquez : admin@ivanvasquez.net
 *
 * Copyright jQuery Foundation and other contributors
 * Released under the MIT license
 * http://jquery.org/license
 *
 * Date: 2016-03-18
 */
(function ( $ ) {   
  var gData = [""];
  var gColumn = 0;
  var gDT = [];

  $.fn.setFilter = function( options ){
    var settings = $.extend({column: 1, data: [""], caseSensitive: false}, options );
    var table = $(this);    
    var dTab = settings.data;
    var cTab = settings.column * 1;
    var sTab = table.selector.substring(1);    
    var icon = $("#table_filters_" + sTab).children().clone()[0];  
    var dataTable = $.fn.DataTable.isDataTable(table.selector);
    gData = dTab;
    gColumn = cTab - 1;
    
    /*Remove icon from other columns and set icon on column*/
    var th = $("th", table.selector);          
    th.each(function(){
      if (!dataTable) {   
        $(this).html($(this).text());
      }
    });    
    if(th.eq(cTab - 1).has("img, div, span, i").size() == 0){
      th.eq(cTab - 1).append(icon);          
    }  
    if(dataTable && dTab[0] == ""){
      th.eq(cTab - 1).html(th.eq(cTab - 1).text());
    }

    /*Remove selected options and set selected*/        
    $("#" + sTab + "-table_filter_" + (cTab - 1) + " li").removeClass("selected");
    if(!dataTable){      
      $("#table_filters_" + sTab + " .table_filter_all").removeClass("selected");
      $("#table_filters_" + sTab + " .table_filter li").removeClass("selected");  
    }
    $("#" + sTab + "-table_filter_" + (cTab - 1) + " .table_filter_" + (cTab - 1)).each(function(){
      for(z = 0; z < dTab.length; z++){        
        if(dTab[z] == $(this).text()){
          $(this).addClass("selected");
        }
      }
    });
    if (gData[0] == "") {
      $("#" + sTab + "-table_filter_" + (cTab - 1) + " .table_filter_all").addClass("selected");
      $("#" + sTab + "-table_filter_" + (cTab - 1) + " .table_filter_" + (cTab - 1)).addClass("selected");
    }
    /*Filter table*/
    if (dataTable) {         
      var nData = dTab;      
      gDT[sTab].columns(cTab - 1).search(dTab.join("|"), true, false, !settings.caseSensitive).draw();      
    }else{            
      var jo = $("tbody", table).find("tr");    
      if (dTab[0] == "") {
          jo.show();        
          return;
      }
      jo.hide();
      jo.filter(function (i, v) {
          var $t = $(this);
          var col = $("td:nth-child(" + settings.column + ")", jo);                 
          var text = $("td", $t).eq(settings.column - 1).text();   
          if(!settings.caseSensitive){            
            dTab = dTab.join('|').toLowerCase().split('|');            
            text = text.toLowerCase();
          }          
          return dTab.indexOf(text) != -1;
      }).show();
    }

    return table;
  };   
  $.fn.filterTable = function( options ) {
    var settings = $.extend({legend: "All Items", icon: "", selected: false, caseSensitive: false, dataTable: false, dtOptions: {}, dtObject: undefined}, options );
    var table = $(this);     
    var dataTable = (settings.dataTable) ? table.DataTable(settings.dtOptions) : undefined;    
    gDT[$(this).selector.substring(1)] = (settings.dtObject != undefined) ? settings.dtObject : dataTable;         
    var container = $("#table_filters_" + $(this).selector.substring(1));       

    function getTableData(column, cs){
      var t = table.find("tbody tr:first td").length; 
      var col = $('td:nth-child('+column+')', table);
      var data = [];
      for (i = 0; i < col.length; ++i) {
        var text = col[i].textContent;
        if(!settings.caseSensitive){
          data = data.join('|').toLowerCase().split('|');
          text = text.toLowerCase();
        }
        if (data.indexOf(text) == -1) {
          data.push(text);          
        }
      }
      return data.sort(function (a, b) {
          return a.toLowerCase().localeCompare(b.toLowerCase());
      }); 
    }   

    $(this).addClass("table_filtered");      
    var t = $(this).find("tbody tr:first td").length;          
    $('body').append('<div id="table_filters_' + table.selector.substring(1) + '" class="filter_container"></div>');      
    $('#table_filters_' + table.selector.substring(1)).append(settings.icon);
    for(x = 1; x < t+1; x++){             
      $('#table_filters_' + table.selector.substring(1)).append('<ul id="' + table.selector.substring(1) + '-' + 'table_filter_' + (x - 1) + '" class="table_filter"></ul>');
      var data = getTableData(x, settings.caseSensitive);  
      var sel = settings.selected ? "selected" : "";
      $("#" + table.selector.substring(1) + '-' + 'table_filter_' + (x - 1)).append('<li id="' + table.selector.substring(1) + '-' + 'table_filter_all_' + (x - 1) + '" class="table_filter_all ' + sel + '">' + settings.legend + '</li>');      
      for(i = 0; i < data.length;i++){
        $("#" + table.selector.substring(1) + '-' + 'table_filter_' + (x - 1)).append('<li id="' + table.selector.substring(1) + '-' + 'table_filter_' + (x - 1) + '_' + i + '" class="table_filter_' + (x - 1) + ' ' + sel + '">' + data[i] + '</li>');
      }
    }     
    
    $(document).ready(function() {         
      $('thead tr th', table.selector).contextmenu(function(e){             
        e.preventDefault();      
        $(this).parent().addClass("filter_header");
        var x = $(this).index();         
        var id = table.selector.substring(1);
        $('#' + id + '-' + 'table_filter_'+ x).finish().show(100).css({top: event.pageY + "px", left: event.pageX + "px"});
      });                        
      $(".table_filter li", '#table_filters_' + table.selector.substring(1)).click(function(e){       
        var id = table.selector;                                  
        $(e.target).toggleClass("selected");
        if(!$(e.target).hasClass("table_filter_all")){                 
          var data = [];
          var col = $(e.target).attr('class').replace("selected", "").replace("table_filter_", "") * 1;            
          $(".table_filter_" + col + ".selected", container.selector).each(function(){               
            data.push($(this).text()); 
          });              
          table.setFilter({column: col + 1, data: data, caseSensitive: settings.caseSensitive});    
        }else{            
          var col = e.target.id.replace("table_filter_all_", "");   
          col = col.substring(col.lastIndexOf("-") + 1) * 1;
          var txt = $(e.target).hasClass("selected") ? [""] : ["h3r3 s0m3 t3xt"];
          var rId = e.target.id.replace("all_", "");
          rId = rId.substring(rId.lastIndexOf('-') + 1); 
          var sTab = e.target.id.replace("_all", "");
          var cTab = sTab.substring(sTab.lastIndexOf("_") + 1);          
          $(e.target).addClass("selected");
          $("#" + sTab + " .table_filter_" + (cTab - 1)).addClass("selected");                       
          table.setFilter({column: col + 1, data: txt, caseSensitive: settings.caseSensitive});
        }
      });
    }).bind("mousedown", function (e) {    
      if ($(e.target).parents(".table_filter").length <= 0) {
          $(".table_filter").hide(100);
      }
    });    

    $("li[class^=table_filter]").filter(function(){        
        return this.innerHTML === "";
    }).remove(); 
    return this; 
  };     
}( jQuery ));