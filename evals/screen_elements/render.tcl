# Original Tk screens; stdout contains ground truth, never used by the detector.
package require Tk
lassign $argv family width height font bg surface ink accent
wm overrideredirect . 1
wm geometry . ${width}x${height}+0+0
. configure -background $bg
option add *Font [list {DejaVu Sans} -$font]
set sx [expr {$width/800.0}]
set sy [expr {$height/520.0}]
set native {}
set rows {}
proc xy {x y} {
    global sx sy
    list [expr {round($x*$sx)}] [expr {round($y*$sy)}]
}
proc dims {x y w h} {
    lassign [xy $x $y] px py
    lassign [xy [expr {$x+$w}] [expr {$y+$h}]] right bottom
    list $px $py $right $bottom
}
proc header {title subtitle} {
    global bg ink font width
    label .title -text $title -background $bg -foreground $ink -anchor w \
        -font [list {DejaVu Sans} -[expr {$font+8}] bold]
    label .subtitle -text $subtitle -background $bg -foreground $ink -anchor w
    lassign [xy 36 24] x y
    place .title -x $x -y $y -width [expr {$width-2*$x}]
    lassign [xy 36 67] x y
    place .subtitle -x $x -y $y -width [expr {$width-2*$x}]
}
proc native {id label x y w h {state active} {role button}} {
    global surface ink bg native
    if {$role eq {entry}} {
        entry .$id -background $surface -foreground $ink -highlightthickness 0 -borderwidth 1 -relief sunken
        .$id insert 0 $label
    } elseif {$role eq {checkbox}} {
        checkbutton .$id -text $label -background $bg -foreground $ink -selectcolor $surface \
            -activebackground $surface -activeforeground $ink -highlightthickness 0 -anchor w
    } else {
        button .$id -text $label -background $surface -foreground $ink -activebackground $surface \
            -activeforeground $ink -highlightthickness 0 -borderwidth 2 -relief raised
    }
    if {$state eq {disabled}} { .$id configure -state disabled }
    lassign [dims $x $y $w $h] x1 y1 x2 y2
    place .$id -x $x1 -y $y1 -width [expr {$x2-$x1}] -height [expr {$y2-$y1}]
    lappend native [list $id $label $role $state]
}
proc copy {id label x y w h} {
    global bg ink
    label .$id -text $label -background $bg -foreground $ink -anchor w
    lassign [dims $x $y $w $h] x1 y1 x2 y2
    place .$id -x $x1 -y $y1 -width [expr {$x2-$x1}] -height [expr {$y2-$y1}]
}
proc sheet {title subtitle} {
    global bg ink width height
    canvas .c -background $bg -borderwidth 0 -highlightthickness 0
    place .c -x 0 -y 0 -width $width -height $height
    .c create text {*}[xy 36 34] -anchor nw -text $title -fill $ink \
        -font [list {DejaVu Sans} -24 bold]
    .c create text {*}[xy 36 68] -anchor nw -text $subtitle -fill $ink
}
proc icon {glyph x y r color} {
    # Original geometry, no font glyphs, icon pack, or borrowed screenshots.
    set t 2
    switch -- $glyph {
        search {
            .c create oval [expr {$x-$r}] [expr {$y-$r}] $x $y -width $t -outline $color
            .c create line $x $y [expr {$x+$r}] [expr {$y+$r}] -width $t -fill $color
        }
        play {
            .c create polygon [expr {$x-$r/2}] [expr {$y-$r}] [expr {$x+$r}] $y \
                [expr {$x-$r/2}] [expr {$y+$r}] -fill $color
        }
        pause {
            foreach dx {-4 4} {
                .c create line [expr {$x+$dx}] [expr {$y-$r}] [expr {$x+$dx}] [expr {$y+$r}] \
                    -width 3 -fill $color
            }
        }
        settings {
            for {set i 0} {$i<8} {incr i} {
                set a [expr {$i*atan(1)}]
                .c create line [expr {$x+($r-3)*cos($a)}] [expr {$y+($r-3)*sin($a)}] \
                    [expr {$x+($r+2)*cos($a)}] [expr {$y+($r+2)*sin($a)}] -width $t -fill $color
            }
            .c create oval [expr {$x-$r+2}] [expr {$y-$r+2}] [expr {$x+$r-2}] [expr {$y+$r-2}] \
                -width $t -outline $color
        }
        expand {
            foreach i {-1 1} {
                foreach j {-1 1} {
                    .c create line [expr {$x+4*$i}] [expr {$y+$r*$j}] [expr {$x+$r*$i}] [expr {$y+$r*$j}] \
                        [expr {$x+$r*$i}] [expr {$y+4*$j}] -width $t -fill $color
                }
            }
        }
        mute {
            .c create polygon [expr {$x-9}] [expr {$y-3}] [expr {$x-5}] [expr {$y-3}] \
                $x [expr {$y-8}] $x [expr {$y+8}] [expr {$x-5}] [expr {$y+3}] \
                [expr {$x-9}] [expr {$y+3}] -fill $color
            .c create line [expr {$x+3}] [expr {$y-4}] [expr {$x+10}] [expr {$y+4}] -width $t -fill $color
            .c create line [expr {$x+3}] [expr {$y+4}] [expr {$x+10}] [expr {$y-4}] -width $t -fill $color
        }
    }
}
proc draw {id label x y w h {glyph {}} {state active} {shape rect}} {
    global rows surface ink accent width height
    lassign [dims $x $y $w $h] x1 y1 x2 y2
    set color [expr {$state eq {disabled} ? {#777777} : $ink}]
    if {$shape eq {circle}} {
        .c create oval $x1 $y1 $x2 $y2 -outline $accent -width 2 -fill $surface
    } else {
        .c create rectangle $x1 $y1 $x2 $y2 -outline $accent -width 2 -fill $surface
    }
    set mx [expr {($x1+$x2)/2}]
    set my [expr {($y1+$y2)/2}]
    if {$glyph ne {}} {
        icon $glyph $mx $my [expr {max(7,min(14,($y2-$y1)/5))}] $color
    } else {
        .c create text $mx $my -text $label -fill $color
    }
    set right [expr {min($width,$x2)}]
    set bottom [expr {min($height,$y2)}]
    set left [expr {max(0,$x1)}]
    set top [expr {max(0,$y1)}]
    set vis [expr {double(($right-$left)*($bottom-$top))/(($x2-$x1)*($y2-$y1))}]
    if {$vis <= 0} { error {control outside screenshot} }
    lappend rows [list $id $label [expr {$glyph eq {} ? {button} : {icon}}] $state \
        $left $top $right $bottom $vis]
}
switch -- $family {
    sync-dialog {
        header {File synchronization} {Choose what this workspace should sync.}
        native folder {Working folder} 36 126 260 38 active entry
        native auto {Automatic sync} 40 192 200 32 active checkbox
        native apply Apply 555 433 98 42
        native cancel Cancel 665 433 98 42
        native reset Reset 40 433 98 42 disabled
    }
    canvas-player {
        sheet {Soundboard} {Controls for the current track}
        draw play Play 235 285 92 78 play active circle
        draw pause Pause 354 285 92 78 pause active circle
        draw mute Mute 473 285 92 78 mute active circle
        draw queue Queue 611 420 145 48
        draw repeat Repeat 48 420 145 48
    }
    render-dialog {
        header {Export document} {Choose the document type and output destination.}
        native pdf PDF 47 136 182 58
        native html HTML 309 136 182 58
        native text Text 570 136 182 58
        native export Export 553 369 200 45
        native cancel Cancel 47 369 115 45
        copy explanation {Export estimates depend on the destination.} 47 304 365 27
    }
    canvas-palette {
        sheet {Drawing tools} {Commands are rendered on a canvas.}
        draw brush Brush 41 136 110 58
        draw line Line 41 212 110 58
        draw fill Fill 41 288 110 58
        draw search Search 689 128 64 56 search
        draw expand Expand 689 196 64 56 expand
        draw group Group 642 419 111 48 {} disabled
    }
    catalog-grid {
        header {Find in catalog} {Use search or choose a category.}
        native query {Search catalog} 259 111 483 42 active entry
        native browse Browse 35 111 178 42
        native audio Audio 36 225 216 82
        native video Video 290 225 216 82
        native images Images 545 225 216 82
        native recent Recent 36 345 216 82
        native pinned Pinned 290 345 216 82
        native archives Archives 545 345 216 82 disabled
    }
    duplicate-panels {
        header {Transfer preferences} {Local copy and backup have separate settings.}
        copy loc {Local copy} 94 132 202 36
        copy remote {Backup} 488 132 202 36
        native first Apply 94 198 202 53
        native second Apply 488 198 202 53
        native restore Restore 488 312 202 43 disabled
        native cancel Cancel 330 421 140 50
    }
    canvas-map {
        sheet {Workspace map} {Tools are in the upper and lower corners.}
        .c create line {*}[xy 150 365] {*}[xy 350 215] {*}[xy 495 350] {*}[xy 665 242] \
            -fill $accent -width 4 -smooth 1
        draw search Search 45 122 65 58 search
        draw settings Settings 680 122 65 58 settings
        draw expand Expand 682 384 65 58 expand
        draw layers Layers 44 389 135 47
        draw locate Locate 195 389 135 47
    }
    canvas-viewport {
        sheet {Clip review} {Some controls are only partly inside the view.}
        .c create text {*}[xy 53 297] -anchor w -text Download -fill $ink
        draw play Play 325 131 94 77 play active circle
        draw mute Mute 442 131 94 77 mute active circle
        draw pause Pause 768 131 80 77 pause
        draw expand Expand -16 402 70 58 expand
        draw trim Trim 469 305 136 50
        draw download Download 469 399 136 50
        draw publish Publish 650 399 113 50 {} disabled
    }
    default { error {unknown layout family} }
}
update
foreach item $native {
    lassign $item id label role state
    set x [winfo x .$id]
    set y [winfo y .$id]
    lappend rows [list $id $label $role $state $x $y \
        [expr {$x+[winfo width .$id]}] [expr {$y+[winfo height .$id]}] 1.0]
}
foreach row $rows { puts [join $row \t] }
puts READY
flush stdout
# Keep the mapped window live while the parent captures the X11 framebuffer.
gets stdin
exit
